import asyncio
import datetime as dt
import logging
from typing import Any, Dict, List, Optional

import httpx

from app.content_generator import generate_birthday_posts
from app.sheet_parser import (
    DEMO_ROWS,
    build_members_from_rows,
    extract_first_name,
    fetch_google_sheet_rows,
    infer_pronoun,
)
from app.storage import (
    add_chat_id,
    get_config,
    get_overrides,
    load_uploaded_rows,
    mark_notified,
    was_notified,
)

logger = logging.getLogger("sguet_bot")
VN_TZ = dt.timezone(dt.timedelta(hours=7))


class BotState:
    def __init__(self) -> None:
        self.cached_rows: Optional[List[List[str]]] = None
        self.source_label: str = "demo"
        self.last_sync_at: Optional[str] = None
        self.last_sync_error: Optional[str] = None
        self.poller_task: Optional[asyncio.Task] = None
        self.active_token: str = ""
        self.bot_username: str = ""


STATE = BotState()


def now_vn() -> dt.datetime:
    return dt.datetime.now(VN_TZ)


async def sync_rows(force_remote: bool = True) -> Dict[str, Any]:
    cfg = get_config()
    sheet_url = (cfg.get("google_sheet_url") or "").strip()

    if sheet_url and force_remote:
        try:
            rows = await fetch_google_sheet_rows(sheet_url)
            STATE.cached_rows = rows
            STATE.source_label = "google_sheet"
            STATE.last_sync_at = now_vn().strftime("%Y-%m-%d %H:%M:%S")
            STATE.last_sync_error = None
            return get_dataset()
        except Exception as e:
            STATE.last_sync_error = str(e)
            logger.warning("Google Sheet sync error: %s", e)

    uploaded = load_uploaded_rows()
    if uploaded and uploaded.get("rows"):
        STATE.cached_rows = uploaded["rows"]
        STATE.source_label = f"uploaded:{uploaded.get('source_name', 'file')}"
        STATE.last_sync_at = uploaded.get("updated_at")
        return get_dataset()

    if STATE.cached_rows is None:
        STATE.cached_rows = DEMO_ROWS
        STATE.source_label = "demo_sample"
        STATE.last_sync_at = now_vn().strftime("%Y-%m-%d %H:%M:%S")
    return get_dataset()


def get_dataset(today: Optional[dt.date] = None) -> Dict[str, Any]:
    rows = STATE.cached_rows if STATE.cached_rows is not None else DEMO_ROWS
    overrides = get_overrides()
    cfg = get_config()
    club_name = cfg.get("club_name") or "SGUET"
    parsed = build_members_from_rows(rows, overrides, today=today or now_vn().date())
    for m in parsed["members"]:
        m["drafts"] = generate_birthday_posts(m, club_name=club_name)
    parsed["source"] = STATE.source_label
    parsed["last_sync_at"] = STATE.last_sync_at
    parsed["last_sync_error"] = STATE.last_sync_error
    return parsed


def parse_advance_days(raw: str) -> List[int]:
    out: List[int] = []
    for part in str(raw or "3,2,0").split(","):
        part = part.strip()
        if part.isdigit():
            val = int(part)
            if 0 <= val <= 30 and val not in out:
                out.append(val)
    return sorted(out, reverse=True) if out else [3, 2, 0]


def format_notification_message(member: Dict[str, Any], days_left: int, club_name: str = "SGUET") -> str:
    if days_left == 0:
        headline = f"🎂 [HÔM NAY SINH NHẬT] {member['full_name']} ({member['dob_display']})"
    else:
        headline = f"⏰ [NHẮC TRƯỚC {days_left} NGÀY - CHUẨN BỊ BÀI ĐĂNG] {member['full_name']} ({member['dob_display']})"

    meta_parts = [
        f"• Thế hệ: {member['gen'] or '⚠️ Thiếu'}",
        f"• Ban: {member['dept'] or '⚠️ Thiếu (đang dùng fallback Đại gia đình SGUET)'}",
        f"• Xưng hô: {member['pronoun'].capitalize()}",
    ]
    if member.get("class_name") or member.get("faculty"):
        meta_parts.append(f"• Lớp/Khoa: {' - '.join(x for x in [member.get('class_name'), member.get('faculty')] if x)}")
    if member.get("fb_link"):
        meta_parts.append(f"• Link FB: {member['fb_link']}")
    else:
        meta_parts.append("• Link FB: ⚠️ Chưa có (cần gắn link tag trước khi đăng)")

    missing = [f for f in member.get("missing_fields", []) if f != "Ngày sinh"]
    warn_line = f"\n⚠️ Cần bổ sung: {', '.join(missing)}\n" if missing else "\n✅ Đủ thông tin đăng bài!\n"

    draft = member["drafts"]["standard"]
    return (
        f"{headline}\n"
        + "\n".join(meta_parts)
        + warn_line
        + "\n📝 GỢI Ý CONTENT ĐĂNG BÀI CHÚC SINH NHẬT:\n"
        + "────────────────────\n"
        + f"{draft}\n"
        + "────────────────────"
    )


async def send_telegram_message(token: str, chat_id: str, text: str) -> Dict[str, Any]:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            url,
            json={
                "chat_id": chat_id,
                "text": text,
                "disable_web_page_preview": True,
            },
        )
        return resp.json()


async def send_webhook_message(webhook_url: str, text: str) -> int:
    payload = {"content": text, "text": text}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(webhook_url, json=payload)
        return resp.status_code


async def dispatch_birthday_alerts(force: bool = False, max_days_override: Optional[int] = None) -> Dict[str, Any]:
    await sync_rows(force_remote=True)
    cfg = get_config()
    dataset = get_dataset()
    today_str = now_vn().strftime("%Y-%m-%d")
    target_days = parse_advance_days(cfg.get("advance_days", "3,2,0"))

    candidates: List[Dict[str, Any]] = []
    for m in dataset["members"]:
        d = m.get("days_until")
        if d is None:
            continue
        if max_days_override is not None:
            if 0 <= d <= max_days_override:
                candidates.append(m)
        elif d in target_days:
            candidates.append(m)

    candidates.sort(key=lambda x: (x["days_until"], x["full_name"]))

    token = (cfg.get("telegram_bot_token") or "").strip()
    chat_ids = [c.strip() for c in str(cfg.get("telegram_chat_ids") or "").split(",") if c.strip()]
    webhook_url = (cfg.get("webhook_url") or "").strip()
    club_name = cfg.get("club_name") or "SGUET"

    sent_count = 0
    skipped_dedupe = 0
    errors: List[str] = []
    previews: List[str] = []

    for m in candidates:
        d = int(m["days_until"])
        dedupe_key = f"{today_str}:{m['member_key']}:d{d}"
        msg = format_notification_message(m, d, club_name=club_name)
        previews.append(msg)

        if not force and was_notified(dedupe_key):
            skipped_dedupe += 1
            continue

        delivered_any = False
        if token and chat_ids:
            for cid in chat_ids:
                try:
                    res = await send_telegram_message(token, cid, msg)
                    if res.get("ok"):
                        delivered_any = True
                    else:
                        errors.append(f"Telegram ({cid}): {res.get('description')}")
                except Exception as e:
                    errors.append(f"Telegram ({cid}): {e}")

        if webhook_url:
            try:
                code = await send_webhook_message(webhook_url, msg)
                if 200 <= code < 300:
                    delivered_any = True
                else:
                    errors.append(f"Webhook HTTP {code}")
            except Exception as e:
                errors.append(f"Webhook: {e}")

        if delivered_any:
            sent_count += 1
            if not force:
                mark_notified(dedupe_key)

    return {
        "date": today_str,
        "target_days": target_days,
        "matched_members": len(candidates),
        "sent_count": sent_count,
        "skipped_dedupe": skipped_dedupe,
        "channels_configured": bool((token and chat_ids) or webhook_url),
        "errors": errors,
        "previews": previews,
    }


def _build_missing_summary_text(dataset: Dict[str, Any]) -> str:
    s = dataset["summary"]
    lines = [
        "📊 BÁO CÁO DỮ LIỆU GIA PHẢ SGUET",
        f"• Tổng thành viên: {s['total']}",
        f"• Đã có Ngày sinh: {s['with_dob']} | ⚠️ Thiếu Ngày sinh: {s['missing_dob']}",
        f"• ⚠️ Thiếu cột Ban: {s['missing_dept']}",
        f"• ⚠️ Thiếu Link FB: {s['missing_fb']}",
        f"• 💡 Phát hiện gợi ý ngày/năm sinh từ Gmail: {s['email_hints_found']} người",
    ]
    hints = [m for m in dataset["members"] if m.get("email_dob_hint")][:12]
    if hints:
        lines.append("\n💡 Gợi ý bổ sung Ngày sinh từ Gmail (top 12):")
        for m in hints:
            lines.append(f"- Dòng {m['sheet_row']} | {m['full_name']} ({m['gen']}): {m['email']} -> gợi ý {m['email_dob_hint']}")
    return "\n".join(lines)


async def _handle_telegram_command(token: str, chat_id: str, text: str) -> None:
    cmd_line = text.strip()
    parts = cmd_line.split(maxsplit=1)
    cmd = parts[0].lower().split("@")[0]
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in {"/start", "/help", "/id"}:
        registered = add_chat_id(chat_id)
        reply = (
            f"👋 Xin chào! Đây là Bot Thông Báo & Gợi Ý Content Sinh Nhật SGUET.\n"
            f"✅ Đã đăng ký Chat ID `{chat_id}` nhận thông báo tự động trước 2-3 ngày!\n"
            f"(Danh sách Chat ID đang nhận: {', '.join(registered)})\n\n"
            "📌 Các lệnh hỗ trợ:\n"
            "• /sinhnhat [số_ngày] — Xem thành viên sắp sinh nhật (mặc định 3 ngày tới) & gợi ý bài chúc\n"
            "• /today — Sinh nhật hôm nay & bài chúc\n"
            "• /thieu — Thống kê thành viên thiếu Ngày sinh / Ban / Link FB & gợi ý từ Gmail\n"
            "• /gen Họ Tên | Thế hệ | Ban | Link_FB | anh/chị — Tạo nhanh bài chúc chuẩn SGUET\n"
            "• /sync — Đồng bộ lại từ Google Sheet ngay lập tức"
        )
        await send_telegram_message(token, chat_id, reply)
        return

    if cmd == "/sync":
        ds = await sync_rows(force_remote=True)
        err = ds.get("last_sync_error")
        msg = (
            f"🔄 Đã đồng bộ nguồn `{ds['source']}` ({ds['summary']['total']} thành viên)."
            if not err
            else f"⚠️ Lỗi đồng bộ Google Sheet: {err}\nĐang dùng dữ liệu cache `{ds['source']}`."
        )
        await send_telegram_message(token, chat_id, msg)
        return

    if cmd in {"/thieu", "/missing"}:
        ds = get_dataset()
        await send_telegram_message(token, chat_id, _build_missing_summary_text(ds))
        return

    if cmd in {"/today", "/sinhnhat", "/upcoming"}:
        window = 0 if cmd == "/today" else (int(arg) if arg.isdigit() else 3)
        ds = get_dataset()
        upcoming = [m for m in ds["members"] if m["days_until"] is not None and 0 <= m["days_until"] <= window]
        upcoming.sort(key=lambda x: (x["days_until"], x["full_name"]))
        if not upcoming:
            await send_telegram_message(token, chat_id, f"📭 Không có thành viên nào có lịch sinh nhật trong {window} ngày tới.")
            return
        for m in upcoming[:8]:
            await send_telegram_message(token, chat_id, format_notification_message(m, int(m["days_until"])))
        return

    if cmd == "/gen":
        if not arg:
            await send_telegram_message(
                token,
                chat_id,
                "Cách dùng:\n/gen Nguyễn Khắc An | S11 | Truyền thông | https://facebook.com/... | anh",
            )
            return
        segs = [s.strip() for s in arg.split("|")]
        full_name = segs[0]
        gen = segs[1] if len(segs) > 1 else ""
        dept = segs[2] if len(segs) > 2 else ""
        fb_link = segs[3] if len(segs) > 3 else ""
        explicit_p = segs[4] if len(segs) > 4 else ""
        pronoun, _ = infer_pronoun(full_name, explicit_p)
        temp_member = {
            "full_name": full_name,
            "first_name": extract_first_name(full_name),
            "gen": gen,
            "dept": dept,
            "fb_link": fb_link,
            "pronoun": pronoun,
            "missing_fields": [],
        }
        posts = generate_birthday_posts(temp_member)
        await send_telegram_message(token, chat_id, posts["standard"])
        return


async def _telegram_poll_loop(token: str) -> None:
    offset = 0
    base_url = f"https://api.telegram.org/bot{token}"
    async with httpx.AsyncClient(timeout=35.0) as client:
        try:
            me = (await client.get(f"{base_url}/getMe")).json()
            if me.get("ok"):
                STATE.bot_username = me["result"].get("username", "")
                # Remove webhook if previously set so getUpdates works cleanly
                await client.post(f"{base_url}/deleteWebhook")
                logger.info("Telegram polling active for @%s", STATE.bot_username)
            else:
                logger.warning("Invalid Telegram token: %s", me)
                return
        except Exception as e:
            logger.warning("Telegram getMe failed: %s", e)
            return

        while True:
            try:
                resp = await client.get(
                    f"{base_url}/getUpdates",
                    params={"offset": offset, "timeout": 25, "allowed_updates": '["message"]'},
                )
                data = resp.json()
                if not data.get("ok"):
                    await asyncio.sleep(5)
                    continue
                for upd in data.get("result", []):
                    offset = upd["update_id"] + 1
                    msg = upd.get("message") or {}
                    text = msg.get("text") or ""
                    chat_id = str((msg.get("chat") or {}).get("id") or "")
                    if chat_id and text.startswith("/"):
                        await _handle_telegram_command(token, chat_id, text)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("Telegram poll loop error: %s", e)
                await asyncio.sleep(5)


async def ensure_telegram_poller() -> None:
    cfg = get_config()
    token = (cfg.get("telegram_bot_token") or "").strip()
    if token == STATE.active_token and STATE.poller_task and not STATE.poller_task.done():
        return
    if STATE.poller_task and not STATE.poller_task.done():
        STATE.poller_task.cancel()
        try:
            await STATE.poller_task
        except asyncio.CancelledError:
            pass
    STATE.active_token = token
    STATE.bot_username = ""
    if token:
        STATE.poller_task = asyncio.create_task(_telegram_poll_loop(token))
