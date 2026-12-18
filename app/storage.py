import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "sguet_bot.db"

DEFAULT_CONFIG: Dict[str, Any] = {
    "google_sheet_url": os.getenv("GOOGLE_SHEET_URL", ""),
    "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
    "telegram_chat_ids": os.getenv("TELEGRAM_CHAT_ID", ""),
    "webhook_url": os.getenv("WEBHOOK_URL", ""),
    "gemini_api_key": os.getenv("GEMINI_API_KEY", ""),
    "advance_days": os.getenv("ADVANCE_DAYS", "3,2,0"),
    "notify_time": os.getenv("NOTIFY_TIME", "08:00"),
    "club_name": os.getenv("CLUB_NAME", "SGUET"),
    "current_gen": os.getenv("CURRENT_GEN", "S13"),
}


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS config (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS overrides (
                member_key TEXT PRIMARY KEY,
                full_name TEXT,
                dob TEXT,
                gen TEXT,
                dept TEXT,
                pronoun TEXT,
                fb_link TEXT,
                notes TEXT,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS uploaded_rows (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                source_name TEXT,
                rows_json TEXT NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notify_log (
                dedupe_key TEXT PRIMARY KEY,
                sent_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def get_config() -> Dict[str, Any]:
    init_db()
    cfg = dict(DEFAULT_CONFIG)
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM config").fetchall()
        for r in rows:
            if r["value"] != "" or not cfg.get(r["key"]):
                cfg[r["key"]] = r["value"]
    # Environment variables explicitly set always populate empty DB keys
    for k, env_val in DEFAULT_CONFIG.items():
        if env_val and not cfg.get(k):
            cfg[k] = env_val
    return cfg


def update_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    init_db()
    with get_conn() as conn:
        for k, v in updates.items():
            if k in DEFAULT_CONFIG and v is not None:
                conn.execute(
                    "INSERT INTO config(key, value) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, str(v).strip()),
                )
        conn.commit()
    return get_config()


def add_chat_id(chat_id: str) -> List[str]:
    cfg = get_config()
    existing = [
        x.strip()
        for x in str(cfg.get("telegram_chat_ids", "")).split(",")
        if x.strip()
    ]
    cid = str(chat_id).strip()
    if cid and cid not in existing:
        existing.append(cid)
        update_config({"telegram_chat_ids": ",".join(existing)})
    return existing


def get_overrides() -> Dict[str, Dict[str, str]]:
    init_db()
    out: Dict[str, Dict[str, str]] = {}
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM overrides").fetchall()
        for r in rows:
            out[r["member_key"]] = {
                "full_name": r["full_name"] or "",
                "dob": r["dob"] or "",
                "gen": r["gen"] or "",
                "dept": r["dept"] or "",
                "pronoun": r["pronoun"] or "",
                "fb_link": r["fb_link"] or "",
                "notes": r["notes"] or "",
            }
    return out


def save_override(member_key: str, data: Dict[str, Optional[str]]) -> Dict[str, str]:
    init_db()
    cur = get_overrides().get(member_key, {})
    merged = {
        "full_name": data.get("full_name") if data.get("full_name") is not None else cur.get("full_name", ""),
        "dob": data.get("dob") if data.get("dob") is not None else cur.get("dob", ""),
        "gen": data.get("gen") if data.get("gen") is not None else cur.get("gen", ""),
        "dept": data.get("dept") if data.get("dept") is not None else cur.get("dept", ""),
        "pronoun": data.get("pronoun") if data.get("pronoun") is not None else cur.get("pronoun", ""),
        "fb_link": data.get("fb_link") if data.get("fb_link") is not None else cur.get("fb_link", ""),
        "notes": data.get("notes") if data.get("notes") is not None else cur.get("notes", ""),
    }
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO overrides(member_key, full_name, dob, gen, dept, pronoun, fb_link, notes, updated_at)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(member_key) DO UPDATE SET
                full_name=excluded.full_name,
                dob=excluded.dob,
                gen=excluded.gen,
                dept=excluded.dept,
                pronoun=excluded.pronoun,
                fb_link=excluded.fb_link,
                notes=excluded.notes,
                updated_at=CURRENT_TIMESTAMP
            """,
            (
                member_key,
                merged["full_name"].strip(),
                merged["dob"].strip(),
                merged["gen"].strip(),
                merged["dept"].strip(),
                merged["pronoun"].strip(),
                merged["fb_link"].strip(),
                merged["notes"].strip(),
            ),
        )
        conn.commit()
    return merged


def save_uploaded_rows(source_name: str, rows: List[List[str]]) -> None:
    init_db()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO uploaded_rows(id, source_name, rows_json, updated_at)
            VALUES(1, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(id) DO UPDATE SET
                source_name=excluded.source_name,
                rows_json=excluded.rows_json,
                updated_at=CURRENT_TIMESTAMP
            """,
            (source_name, json.dumps(rows, ensure_ascii=False)),
        )
        conn.commit()


def load_uploaded_rows() -> Optional[Dict[str, Any]]:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT source_name, rows_json, updated_at FROM uploaded_rows WHERE id = 1").fetchone()
        if not row:
            return None
        return {
            "source_name": row["source_name"],
            "rows": json.loads(row["rows_json"]),
            "updated_at": row["updated_at"],
        }


def was_notified(dedupe_key: str) -> bool:
    init_db()
    with get_conn() as conn:
        r = conn.execute("SELECT 1 FROM notify_log WHERE dedupe_key = ?", (dedupe_key,)).fetchone()
        return r is not None


def mark_notified(dedupe_key: str) -> None:
    init_db()
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO notify_log(dedupe_key) VALUES(?)",
            (dedupe_key,),
        )
        conn.commit()
