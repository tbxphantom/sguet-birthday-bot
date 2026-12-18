from contextlib import asynccontextmanager
import datetime as dt
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from app.bot_service import (
    STATE,
    VN_TZ,
    dispatch_birthday_alerts,
    ensure_telegram_poller,
    get_dataset,
    sync_rows,
)
from app.content_generator import generate_ai_variation, generate_birthday_posts
from app.sheet_parser import extract_first_name, infer_pronoun, parse_uploaded_file_bytes
from app.storage import get_config, init_db, save_override, save_uploaded_rows, update_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("sguet_main")

scheduler = AsyncIOScheduler(timezone=VN_TZ)
STATIC_DIR = Path(__file__).resolve().parent / "static"


def reschedule_daily_job() -> None:
    cfg = get_config()
    raw_time = (cfg.get("notify_time") or "08:00").strip()
    try:
        hh, mm = [int(x) for x in raw_time.split(":", 1)]
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            hh, mm = 8, 0
    except Exception:
        hh, mm = 8, 0

    if scheduler.get_job("daily_birthday_check"):
        scheduler.remove_job("daily_birthday_check")

    scheduler.add_job(
        dispatch_birthday_alerts,
        CronTrigger(hour=hh, minute=mm, timezone=VN_TZ),
        id="daily_birthday_check",
        kwargs={"force": False},
        replace_existing=True,
    )
    logger.info("Scheduled daily birthday check at %02d:%02d (UTC+7)", hh, mm)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    await sync_rows(force_remote=True)
    reschedule_daily_job()
    scheduler.start()
    await ensure_telegram_poller()
    yield
    if STATE.poller_task and not STATE.poller_task.done():
        STATE.poller_task.cancel()
    scheduler.shutdown(wait=False)


app = FastAPI(title="SGUET Birthday & Content Bot", version="1.0.0", lifespan=lifespan)


class ConfigUpdatePayload(BaseModel):
    google_sheet_url: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    telegram_chat_ids: Optional[str] = None
    webhook_url: Optional[str] = None
    gemini_api_key: Optional[str] = None
    advance_days: Optional[str] = None
    notify_time: Optional[str] = None
    club_name: Optional[str] = None


class OverridePayload(BaseModel):
    full_name: Optional[str] = None
    dob: Optional[str] = None
    gen: Optional[str] = None
    dept: Optional[str] = None
    pronoun: Optional[str] = None
    fb_link: Optional[str] = None
    notes: Optional[str] = None


class QuickGenPayload(BaseModel):
    full_name: str
    gen: str = "S11"
    dept: str = "Truyền thông"
    pronoun: str = ""
    fb_link: str = ""
    use_ai: bool = False


@app.get("/health")
async def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "sguet-birthday-bot",
        "source": STATE.source_label,
        "bot_username": STATE.bot_username,
        "time_vn": dt.datetime.now(VN_TZ).isoformat(),
    }


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/state")
async def api_state() -> Dict[str, Any]:
    cfg = get_config()
    masked_cfg = dict(cfg)
    if masked_cfg.get("telegram_bot_token"):
        tok = masked_cfg["telegram_bot_token"]
        masked_cfg["telegram_bot_token_masked"] = tok[:8] + "..." + tok[-4:] if len(tok) > 12 else "***"
    else:
        masked_cfg["telegram_bot_token_masked"] = ""
    if masked_cfg.get("gemini_api_key"):
        gk = masked_cfg["gemini_api_key"]
        masked_cfg["gemini_api_key_masked"] = gk[:6] + "..." + gk[-4:] if len(gk) > 10 else "***"
    else:
        masked_cfg["gemini_api_key_masked"] = ""
    masked_cfg.pop("telegram_bot_token", None)
    masked_cfg.pop("gemini_api_key", None)

    ds = get_dataset()
    return {
        "config": masked_cfg,
        "has_telegram_token": bool(cfg.get("telegram_bot_token")),
        "has_gemini_key": bool(cfg.get("gemini_api_key")),
        "bot_username": STATE.bot_username,
        "dataset": ds,
    }


@app.post("/api/config")
async def api_update_config(payload: ConfigUpdatePayload) -> Dict[str, Any]:
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    # Prevent overwriting secret with empty string if user didn't touch password field
    if updates.get("telegram_bot_token") == "__KEEP__":
        updates.pop("telegram_bot_token")
    if updates.get("gemini_api_key") == "__KEEP__":
        updates.pop("gemini_api_key")

    update_config(updates)
    reschedule_daily_job()
    await ensure_telegram_poller()
    if "google_sheet_url" in updates and updates["google_sheet_url"]:
        await sync_rows(force_remote=True)
    return await api_state()


@app.post("/api/sync")
async def api_sync() -> Dict[str, Any]:
    await sync_rows(force_remote=True)
    return await api_state()


@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...)) -> Dict[str, Any]:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="File rỗng.")
    try:
        rows = parse_uploaded_file_bytes(file.filename or "sheet.csv", raw)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    save_uploaded_rows(file.filename or "uploaded_sheet", rows)
    STATE.cached_rows = rows
    STATE.source_label = f"uploaded:{file.filename}"
    STATE.last_sync_error = None
    return await api_state()


@app.post("/api/members/{member_key}/override")
async def api_save_override(member_key: str, payload: OverridePayload) -> Dict[str, Any]:
    save_override(member_key, payload.model_dump())
    return await api_state()


@app.post("/api/generate")
async def api_generate(payload: QuickGenPayload) -> Dict[str, Any]:
    cfg = get_config()
    pronoun, p_source = infer_pronoun(payload.full_name, payload.pronoun)
    member = {
        "full_name": payload.full_name.strip(),
        "first_name": extract_first_name(payload.full_name),
        "gen": payload.gen.strip(),
        "dept": payload.dept.strip(),
        "pronoun": pronoun,
        "pronoun_source": p_source,
        "fb_link": payload.fb_link.strip(),
        "missing_fields": [
            f
            for f, val in [("Thế hệ", payload.gen.strip()), ("Ban", payload.dept.strip()), ("Link Facebook", payload.fb_link.strip())]
            if not val
        ],
    }
    drafts = generate_birthday_posts(member, club_name=cfg.get("club_name") or "SGUET")
    if payload.use_ai and cfg.get("gemini_api_key"):
        try:
            drafts["ai_variation"] = await generate_ai_variation(
                member,
                drafts["standard"],
                cfg["gemini_api_key"],
                club_name=cfg.get("club_name") or "SGUET",
            )
        except Exception as e:
            drafts["ai_error"] = str(e)
    return {"member": member, "drafts": drafts}


@app.post("/api/notify/test")
async def api_notify_test(days: int = 3) -> Dict[str, Any]:
    return await dispatch_birthday_alerts(force=True, max_days_override=days)


@app.api_route("/api/cron/run", methods=["GET", "POST"])
async def api_cron_run(force: bool = False) -> JSONResponse:
    result = await dispatch_birthday_alerts(force=force)
    return JSONResponse(result)
