import csv
import datetime as dt
import hashlib
import io
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import httpx


def strip_accents(text: str) -> str:
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "D")
    return "".join(
        c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn"
    )


def norm_header(text: str) -> str:
    s = strip_accents(str(text or "")).lower().strip()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


FEMALE_MIDDLES = {"thi", "dieu", "thu", "quynh", "hoai", "phuong", "ngoc", "khanh", "thuy"}
MALE_MIDDLES = {"van", "duc", "khac", "cong", "tien", "dang", "viet", "quoc", "duy", "phi", "dinh", "huu", "manh", "ba", "xuan", "quang", "minh", "tuan"}
FEMALE_GIVENS = {
    "trang", "lien", "thu", "hien", "yen", "nhan", "duyen", "quy", "han", "thuy",
    "thao", "huong", "linh", "lan", "mai", "nga", "ha", "nhung", "vy", "anh",
    "chi", "ngan", "my", "huyen", "trinh", "tram", "dung", "phuong", "ngoc", "chau",
    "diep", "ly", "anh", "van", "oanh", "loan", "nhi", "quyen",
}
MALE_GIVENS = {
    "huan", "dung", "hai", "cuong", "dao", "son", "nam", "thanh", "hoang", "hieu",
    "thieu", "tuan", "vu", "quan", "long", "an", "minh", "duc", "hung", "manh",
    "kien", "dat", "phong", "thang", "khanh", "phuc", "loc", "tai", "binh", "viet",
    "khoa", "khang", "bach", "tung", "lam", "duong", "huy", "quang", "trung", "nghia",
}


def infer_pronoun(full_name: str, explicit_gender: str = "") -> Tuple[str, str]:
    """
    Returns (pronoun: 'anh'|'chị'|'bạn', source: 'explicit'|'inferred'|'ambiguous').
    """
    g = norm_header(explicit_gender)
    if g in {"nam", "male", "m", "anh", "chang trai", "boy"}:
        return "anh", "explicit"
    if g in {"nu", "female", "f", "chi", "co gai", "girl"}:
        return "chị", "explicit"
    if g in {"ban"}:
        return "bạn", "explicit"

    tokens = [strip_accents(t).lower() for t in full_name.strip().split() if t.strip()]
    if not tokens:
        return "anh", "ambiguous"

    given = tokens[-1]
    middles = set(tokens[1:-1])

    if "thi" in middles:
        return "chị", "inferred"
    if "van" in middles or "duc" in middles or "khac" in middles or "cong" in middles:
        return "anh", "inferred"

    # Special Vietnamese given-name disambiguation (e.g. Tuấn Anh vs Ngọc Anh, Tiến Dũng vs Thùy Dung)
    raw_tokens = [t.lower() for t in full_name.strip().split() if t.strip()]
    raw_given = raw_tokens[-1]
    if raw_given == "dũng":
        return "anh", "inferred"
    if raw_given == "dung":
        return "chị", "inferred"
    if given == "anh" and len(tokens) >= 2:
        prev = tokens[-2]
        if prev in {"tuan", "the", "viet", "duc", "quoc", "hoang", "quang", "hung", "duy"}:
            return "anh", "inferred"
        if prev in {"ngoc", "phuong", "quynh", "lan", "mai", "van", "kim", "hong", "tram", "bao", "dieu"}:
            return "chị", "inferred"

    if given in MALE_GIVENS and given not in FEMALE_GIVENS:
        return "anh", "inferred"
    if given in FEMALE_GIVENS and given not in MALE_GIVENS:
        return "chị", "inferred"
    if middles & FEMALE_MIDDLES and not (middles & MALE_MIDDLES):
        return "chị", "inferred"
    if middles & MALE_MIDDLES and not (middles & FEMALE_MIDDLES):
        return "anh", "inferred"

    return "anh", "ambiguous"


def extract_first_name(full_name: str) -> str:
    parts = [p for p in str(full_name or "").strip().split() if p]
    return parts[-1] if parts else ""


def parse_dob(raw: Any) -> Tuple[Optional[int], Optional[int], Optional[int], str]:
    """
    Parses Vietnamese date strings like '27/6/1996', '28-12-1996', '27/06', '1997-03-24'.
    Returns (day, month, year, normalized_display).
    """
    if raw is None:
        return None, None, None, ""
    if isinstance(raw, (dt.date, dt.datetime)):
        return raw.day, raw.month, raw.year, f"{raw.day:02d}/{raw.month:02d}/{raw.year}"

    s = str(raw).strip()
    if not s:
        return None, None, None, ""

    # ISO YYYY-MM-DD
    m_iso = re.match(r"^(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})$", s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return d, mo, y, f"{d:02d}/{mo:02d}/{y}"

    # DD/MM/YYYY or DD/MM/YY
    m_dmy = re.match(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$", s)
    if m_dmy:
        d, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if y < 100:
            y += 1900 if y >= 50 else 2000
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return d, mo, y, f"{d:02d}/{mo:02d}/{y}"

    # DD/MM (without year)
    m_dm = re.match(r"^(\d{1,2})[/\-.](\d{1,2})$", s)
    if m_dm:
        d, mo = int(m_dm.group(1)), int(m_dm.group(2))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return d, mo, None, f"{d:02d}/{mo:02d}"

    return None, None, None, s


def extract_email_dob_hint(email: str) -> str:
    """
    Detects birthday hints embedded in email addresses like:
    - trangpham2808@gmail.com -> 28/08
    - phanduchuan2706@gmail.com -> 27/06
    - vanhieuls1997@gmail.com -> năm 1997
    """
    if not email or "@" not in email:
        return ""
    local = email.split("@", 1)[0]
    digits = re.findall(r"\d+", local)
    for seq in digits:
        if len(seq) == 8:
            d, m, y = int(seq[:2]), int(seq[2:4]), int(seq[4:])
            if 1 <= d <= 31 and 1 <= m <= 12 and 1985 <= y <= 2015:
                return f"{d:02d}/{m:02d}/{y}"
        if len(seq) == 6:
            d, m, y2 = int(seq[:2]), int(seq[2:4]), int(seq[4:])
            if 1 <= d <= 31 and 1 <= m <= 12:
                y = 1900 + y2 if y2 >= 85 else 2000 + y2
                if 1985 <= y <= 2015:
                    return f"{d:02d}/{m:02d}/{y}"
        if len(seq) == 4:
            val = int(seq)
            if 1988 <= val <= 2012:
                return f"năm {val}"
            d, m = int(seq[:2]), int(seq[2:])
            if 1 <= d <= 31 and 1 <= m <= 12:
                return f"{d:02d}/{m:02d}"
    return ""


def days_until_birthday(day: Optional[int], month: Optional[int], today: dt.date) -> Optional[int]:
    if not day or not month:
        return None
    for year_offset in (0, 1):
        target_year = today.year + year_offset
        try:
            bday = dt.date(target_year, month, day)
        except ValueError:
            # Feb 29 on non-leap year -> celebrate Feb 28
            if month == 2 and day == 29:
                bday = dt.date(target_year, 2, 28)
            else:
                return None
        delta = (bday - today).days
        if delta >= 0:
            return delta
    return None


def extract_sheet_id_and_gid(sheet_url: str) -> Tuple[str, str]:
    s = sheet_url.strip()
    m_id = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", s)
    sheet_id = m_id.group(1) if m_id else s
    m_gid = re.search(r"[?#&]gid=(\d+)", s)
    gid = m_gid.group(1) if m_gid else "0"
    return sheet_id, gid


async def fetch_google_sheet_rows(sheet_url: str) -> List[List[str]]:
    sheet_id, gid = extract_sheet_id_and_gid(sheet_url)
    if not sheet_id or "/" in sheet_id:
        raise ValueError("Link Google Sheet không hợp lệ. Hãy dán link dạng https://docs.google.com/spreadsheets/d/.../edit")

    urls = [
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}",
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&gid={gid}",
    ]
    last_err = ""
    async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
        for url in urls:
            resp = await client.get(url)
            content_type = resp.headers.get("content-type", "")
            text = resp.text
            if resp.status_code == 200 and "text/html" not in content_type and not text.lstrip().startswith("<!DOCTYPE html"):
                reader = csv.reader(io.StringIO(text))
                return [list(r) for r in reader]
            last_err = f"HTTP {resp.status_code} ({content_type})"

    raise RuntimeError(
        f"Không đọc được trực tiếp từ Google Sheet ({last_err}). "
        "Hãy bật 'Bất kỳ ai có đường liên kết đều có thể xem' (Anyone with the link -> Viewer) hoặc tải file .xlsx/.csv lên Dashboard."
    )


def parse_uploaded_file_bytes(filename: str, raw_bytes: bytes) -> List[List[str]]:
    lower = filename.lower()
    if lower.endswith(".xlsx") or lower.endswith(".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
        ws = wb.active
        rows: List[List[str]] = []
        for row in ws.iter_rows(values_only=True):
            rows.append(["" if cell is None else (cell.strftime("%d/%m/%Y") if isinstance(cell, (dt.date, dt.datetime)) else str(cell).strip()) for cell in row])
        return rows
    # CSV / TSV fallback
    for enc in ("utf-8-sig", "utf-8", "cp1258", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            reader = csv.reader(io.StringIO(text))
            return [list(r) for r in reader]
        except UnicodeDecodeError:
            continue
    raise ValueError("Không thể giải mã file CSV/XLSX.")


HEADER_ALIASES = {
    "full_name": {"ho va ten", "ho ten", "ten", "full name", "name", "thanh vien"},
    "dob": {"ngay sinh", "sinh nhat", "dob", "birthday", "date of birth", "ngay thang nam sinh"},
    "gen": {"the he", "gen", "khoa clb", "generation"},
    "dept": {"ban", "nha", "bo phan", "department", "team", "ban chuyen mon"},
    "student_id": {"ma sinh vien", "msv", "mssv", "student id"},
    "email": {"gmail", "email", "mail"},
    "class_name": {"lop", "lop khoa hoc", "class"},
    "faculty": {"khoa vien", "khoa", "vien", "nganh"},
    "fb_link": {"link facebook", "facebook", "fb", "link fb", "url facebook", "profile"},
    "gender": {"gioi tinh", "xung ho", "gender", "sex"},
}


def detect_header_mapping(rows: List[List[str]]) -> Tuple[int, Dict[str, int]]:
    best_row_idx = -1
    best_map: Dict[str, int] = {}

    for idx, row in enumerate(rows[:20]):
        col_map: Dict[str, int] = {}
        for c_idx, cell in enumerate(row):
            nh = norm_header(cell)
            if not nh:
                continue
            for field, aliases in HEADER_ALIASES.items():
                if field not in col_map and (nh in aliases or any(nh.startswith(a + " ") for a in aliases)):
                    col_map[field] = c_idx
        if "full_name" in col_map and len(col_map) >= 2 and len(col_map) > len(best_map):
            best_row_idx = idx
            best_map = col_map

    if best_row_idx == -1:
        # Fallback to GIA PHẢ SGUET positional columns:
        # A: Họ và tên | B: Ngày sinh | C: Thế hệ | D: Ban | E/F: Mã SV | G: Gmail | H: Lớp | I: Khoa/Viện
        best_row_idx = 0
        best_map = {
            "full_name": 0,
            "dob": 1,
            "gen": 2,
            "dept": 3,
            "student_id": 4,
            "email": 5,
            "class_name": 6,
            "faculty": 7,
        }
    return best_row_idx, best_map


def make_member_key(row_number: int, full_name: str, gen: str, student_id: str, email: str) -> str:
    anchor = student_id or email or f"{strip_accents(full_name).lower()}_{gen.lower()}_{row_number}"
    digest = hashlib.sha1(anchor.encode("utf-8")).hexdigest()[:10]
    return f"m_{digest}"


def build_members_from_rows(
    rows: List[List[str]],
    overrides: Dict[str, Dict[str, str]],
    today: Optional[dt.date] = None,
) -> Dict[str, Any]:
    if today is None:
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).date()

    if not rows:
        return {"members": [], "summary": {"total": 0, "missing_dob": 0, "missing_dept": 0, "missing_fb": 0, "upcoming_3d": 0}}

    header_idx, col_map = detect_header_mapping(rows)
    members: List[Dict[str, Any]] = []

    def get_cell(r: List[str], field: str) -> str:
        c = col_map.get(field)
        if c is None or c >= len(r):
            return ""
        return str(r[c] or "").strip()

    for r_idx in range(header_idx + 1, len(rows)):
        r = rows[r_idx]
        if not any(str(x or "").strip() for x in r):
            continue

        raw_name = get_cell(r, "full_name")
        if not raw_name or norm_header(raw_name) in HEADER_ALIASES["full_name"]:
            continue

        raw_gen = get_cell(r, "gen")
        student_id = get_cell(r, "student_id")
        email = get_cell(r, "email")
        member_key = make_member_key(r_idx + 1, raw_name, raw_gen, student_id, email)
        ov = overrides.get(member_key, {})

        full_name = ov.get("full_name") or raw_name
        dob_raw = ov.get("dob") or get_cell(r, "dob")
        gen = ov.get("gen") or raw_gen
        dept = ov.get("dept") or get_cell(r, "dept")
        fb_link = ov.get("fb_link") or get_cell(r, "fb_link")
        gender_raw = ov.get("pronoun") or get_cell(r, "gender")
        class_name = get_cell(r, "class_name")
        faculty = get_cell(r, "faculty")

        day, month, year, dob_display = parse_dob(dob_raw)
        days_left = days_until_birthday(day, month, today)
        pronoun, pronoun_source = infer_pronoun(full_name, gender_raw)
        email_hint = extract_email_dob_hint(email) if not (day and month) else ""

        missing_fields: List[str] = []
        if not (day and month):
            missing_fields.append("Ngày sinh")
        if not dept:
            missing_fields.append("Ban")
        if not gen:
            missing_fields.append("Thế hệ")
        if not fb_link:
            missing_fields.append("Link Facebook")
        if pronoun_source == "ambiguous":
            missing_fields.append("Xưng hô (Anh/Chị)")

        age_turning = (today.year - year + (1 if days_left is not None and (month, day) < (today.month, today.day) else 0)) if year else None

        members.append(
            {
                "member_key": member_key,
                "sheet_row": r_idx + 1,
                "full_name": full_name,
                "first_name": extract_first_name(full_name),
                "dob_raw": dob_raw,
                "dob_display": dob_display,
                "birth_day": day,
                "birth_month": month,
                "birth_year": year,
                "age_turning": age_turning,
                "days_until": days_left,
                "gen": gen,
                "dept": dept,
                "pronoun": pronoun,
                "pronoun_source": pronoun_source,
                "fb_link": fb_link,
                "student_id": student_id,
                "email": email,
                "email_dob_hint": email_hint,
                "class_name": class_name,
                "faculty": faculty,
                "missing_fields": missing_fields,
                "has_override": bool(ov),
                "notes": ov.get("notes", ""),
            }
        )

    summary = {
        "total": len(members),
        "with_dob": sum(1 for m in members if m["birth_day"] and m["birth_month"]),
        "missing_dob": sum(1 for m in members if "Ngày sinh" in m["missing_fields"]),
        "missing_dept": sum(1 for m in members if "Ban" in m["missing_fields"]),
        "missing_fb": sum(1 for m in members if "Link Facebook" in m["missing_fields"]),
        "email_hints_found": sum(1 for m in members if m["email_dob_hint"]),
        "today_count": sum(1 for m in members if m["days_until"] == 0),
        "upcoming_3d": sum(1 for m in members if m["days_until"] is not None and 0 <= m["days_until"] <= 3),
        "upcoming_7d": sum(1 for m in members if m["days_until"] is not None and 0 <= m["days_until"] <= 7),
    }
    return {"members": members, "summary": summary, "detected_columns": col_map, "header_row": header_idx + 1}


DEMO_ROWS: List[List[str]] = [
    ["GIA PHẢ DÒNG HỌ SG - SGUET", "", "", "", "", "", "", "", ""],
    ["", "", "", "", "", "", "", "", ""],
    ["Họ và tên", "Ngày sinh", "Thế hệ", "Ban", "Link Facebook", "Mã sinh viên", "Gmail", "Lớp", "Khoa/Viện"],
    [
        "Lê Quỳnh Trang",
        "18/12/1995",
        "S3",
        "Đối ngoại",
        "",
        "13020412",
        "quynhtrang.sguet@gmail.com",
        "K59N",
        "KHOA CÔNG NGHỆ THÔNG TIN",
    ],
    [
        "Nguyễn Văn Đạo",
        "20/12/1996",
        "S4",
        "",
        "",
        "14020094",
        "hoangdaok59uet@gmail.com",
        "K59H",
        "KHOA CƠ HỌC KỸ THUẬT & TỰ ĐỘNG HOÁ",
    ],
    [
        "Trần Minh Quân",
        "20/12/2003",
        "S11",
        "Sự kiện",
        "https://www.facebook.com/groups/3811021055857781/user/100028491029384/",
        "21020455",
        "minhquan.uet@gmail.com",
        "K66CB",
        "KHOA CÔNG NGHỆ THÔNG TIN",
    ],
    [
        "Nguyễn Khắc An",
        "21/12/2003",
        "S11",
        "Truyền thông",
        "https://www.facebook.com/groups/3811021055857781/user/100014239770496/",
        "21020101",
        "khacan.sguet@gmail.com",
        "K66CA",
        "KHOA CÔNG NGHỆ THÔNG TIN",
    ],
    [
        "Phạm Thị Hoài Trang",
        "",
        "S0",
        "",
        "",
        "",
        "trangpham2808@gmail.com",
        "K56V",
        "KHOA VẬT LÝ KỸ THUẬT & CÔNG NGHỆ NANO",
    ],
    [
        "Phan Đức Huân",
        "",
        "S4",
        "Hậu cần - Kỹ thuật",
        "",
        "15022288",
        "phanduchuan2706@gmail.com",
        "K60ĐA",
        "KHOA ĐIỆN TỬ VIỄN THÔNG",
    ],
]
