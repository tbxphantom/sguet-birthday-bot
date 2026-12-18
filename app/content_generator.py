from typing import Any, Dict, List
import httpx


def _person_noun_upper(pronoun: str) -> str:
    p = (pronoun or "anh").strip().lower()
    if p == "chị":
        return "CÔ GÁI"
    if p == "anh":
        return "CHÀNG TRAI"
    return "THÀNH VIÊN"


def generate_birthday_posts(member: Dict[str, Any], club_name: str = "SGUET") -> Dict[str, Any]:
    """
    Generates SGUET birthday post drafts matching the official SGUET template
    plus warm & energetic variations, gracefully adapting when Ban or Link FB is missing.
    """
    full_name = (member.get("full_name") or "").strip()
    first_name = (member.get("first_name") or full_name.split()[-1] if full_name else "bạn").strip()
    pronoun = (member.get("pronoun") or "anh").strip().lower()
    pronoun_upper = pronoun.upper()
    noun_upper = _person_noun_upper(pronoun)
    gen = (member.get("gen") or "").strip()
    dept = (member.get("dept") or "").strip()
    fb_link = (member.get("fb_link") or "").strip()

    tag_markdown = f"[{first_name}]({fb_link})" if fb_link else first_name

    if dept:
        house_upper = f"NHÀ {dept.upper()}"
        badge_line = f"{gen} {dept}".strip() if gen else dept
        house_phrase = f"nhà {dept}"
    else:
        house_upper = f"ĐẠI GIA ĐÌNH {club_name.upper()}"
        badge_line = f"{gen} {club_name}".strip() if gen else club_name
        house_phrase = f"đại gia đình {club_name}"

    # Template 1: Chuẩn mẫu gốc SGUET (1:1 với bài mẫu Nguyễn Khắc An – S11 Truyền thông)
    standard_post = (
        f"THÊM MỘT TUỔI MỚI, THÊM MỘT NĂM RỰC RỠ CỦA {noun_upper} {house_upper}!!!\n"
        f"Hôm nay, hãy cùng {club_name} gửi những lời chúc tốt đẹp nhất đến {pronoun} {tag_markdown} – {badge_line} nhé!\n"
        f"Là một trong những gương mặt của {house_phrase}, {pronoun} {first_name} đã cùng {club_name} lưu giữ thêm thật nhiều khoảnh khắc và kỷ niệm đáng nhớ. "
        f"Nhân ngày đặc biệt này, mong rằng {pronoun} sẽ luôn giữ được sự nhiệt huyết, tinh thần tích cực và tiếp tục có thêm nhiều trải nghiệm thú vị trên chặng đường phía trước!\n"
        f"{club_name} chúc {pronoun} tuổi mới thật nhiều sức khỏe, niềm vui, học tập và công việc đều thuận lợi. "
        f"Mong mọi dự định của {pronoun} đều suôn sẻ, những điều tốt đẹp sẽ luôn tìm đến và mỗi ngày đều có thêm thật nhiều lý do để vui vẻ!\n"
        f"HAPPY BIRTHDAY {pronoun_upper} {full_name.upper()}!"
    )

    # Template 2: Ấm áp & Tri ân kỷ niệm (phù hợp cả các anh chị cựu thành viên S0-S10)
    warm_post = (
        f"CHÚC MỪNG SINH NHẬT {noun_upper} {house_upper} – {full_name.upper()}!!!\n"
        f"Hôm nay là một ngày thật đặc biệt! Hãy cùng đại gia đình {club_name} gửi ngàn lời chúc yêu thương nhất tới {pronoun} {tag_markdown} – {badge_line} nhé!\n"
        f"Cảm ơn {pronoun} {first_name} vì đã luôn là một mảnh ghép tuyệt vời của {house_phrase}, cùng {club_name} viết nên biết bao kỷ niệm thanh xuân rực rỡ. "
        f"Bước sang tuổi mới, chúc {pronoun} luôn tràn đầy năng lượng, giữ vững ngọn lửa đam mê và gặt hái thật nhiều thành công mới trên con đường mình đã chọn!\n"
        f"Chúc {pronoun} tuổi mới bình an, hạnh phúc, vạn sự hanh thông và luôn mỉm cười thật tươi mỗi ngày!\n"
        f"HAPPY BIRTHDAY {pronoun_upper} {full_name.upper()}!"
    )

    # Template 3: Năng động & Bùng nổ
    energetic_post = (
        f"LOA LOA LOA! LÊN NHẠC MỪNG TUỔI MỚI {noun_upper} {house_upper} THÔI NÀO!!!\n"
        f"Cả nhà ơi, hôm nay chính là ngày sinh nhật của {pronoun} {tag_markdown} – {badge_line} đó!\n"
        f"Nhắc đến {house_phrase} là không thể quên sự nhiệt huyết và nguồn năng lượng tích cực của {pronoun} {first_name}. "
        f"Sang tuổi mới, {club_name} chúc {pronoun} luôn bùng nổ, chân cứng đá mềm, mọi deadline hay thử thách đều vượt qua nhẹ tênh!\n"
        f"Chúc {pronoun} một ngày sinh nhật ngập tràn quà, hoa, lời chúc và một tuổi mới rực rỡ hơn bao giờ hết!\n"
        f"HAPPY BIRTHDAY {pronoun_upper} {full_name.upper()}!"
    )

    missing_warnings: List[str] = list(member.get("missing_fields") or [])

    return {
        "standard": standard_post,
        "warm": warm_post,
        "energetic": energetic_post,
        "missing_warnings": missing_warnings,
    }


async def generate_ai_variation(
    member: Dict[str, Any],
    base_draft: str,
    gemini_api_key: str,
    club_name: str = "SGUET",
) -> str:
    if not gemini_api_key:
        return base_draft

    prompt = (
        f"Bạn là admin fanpage CLB {club_name} (CLB Hỗ trợ Sinh viên ĐH Công nghệ - ĐHQGHN). "
        f"Hãy viết một biến thể bài đăng chúc mừng sinh nhật thật tự nhiên, ấm áp, giữ đúng cấu trúc 5 đoạn và tinh thần của bài mẫu dưới đây "
        f"(giữ nguyên link tag markdown nếu có, giữ câu kết HAPPY BIRTHDAY IN HOA ở dòng cuối, không dùng icon quá lố):\n\n{base_draft}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_api_key}"
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
            or base_draft
        )
