import datetime as dt
import unittest

from app.content_generator import generate_birthday_posts
from app.sheet_parser import DEMO_ROWS, build_members_from_rows


class TestSguetBot(unittest.TestCase):
    def test_exact_sguet_template_and_parser(self):
        expected = (
            "THÊM MỘT TUỔI MỚI, THÊM MỘT NĂM RỰC RỠ CỦA CHÀNG TRAI NHÀ TRUYỀN THÔNG!!!\n"
            "Hôm nay, hãy cùng SGUET gửi những lời chúc tốt đẹp nhất đến anh [An](https://www.facebook.com/groups/3811021055857781/user/100014239770496/) – S11 Truyền thông nhé!\n"
            "Là một trong những gương mặt của nhà Truyền thông, anh An đã cùng SGUET lưu giữ thêm thật nhiều khoảnh khắc và kỷ niệm đáng nhớ. Nhân ngày đặc biệt này, mong rằng anh sẽ luôn giữ được sự nhiệt huyết, tinh thần tích cực và tiếp tục có thêm nhiều trải nghiệm thú vị trên chặng đường phía trước!\n"
            "SGUET chúc anh tuổi mới thật nhiều sức khỏe, niềm vui, học tập và công việc đều thuận lợi. Mong mọi dự định của anh đều suôn sẻ, những điều tốt đẹp sẽ luôn tìm đến và mỗi ngày đều có thêm thật nhiều lý do để vui vẻ!\n"
            "HAPPY BIRTHDAY ANH NGUYỄN KHẮC AN!"
        )
        ds = build_members_from_rows(DEMO_ROWS, {}, today=dt.date(2026, 12, 18))
        an = next(m for m in ds["members"] if m["full_name"] == "Nguyễn Khắc An")
        posts = generate_birthday_posts(an)
        self.assertEqual(posts["standard"], expected)

        # Check upcoming 3-day window (18/12 = 0d, 2x 20/12 = 2d, 21/12 = 3d -> 4 members)
        self.assertEqual(ds["summary"]["upcoming_3d"], 4)
        self.assertEqual(ds["summary"]["missing_dob"], 2)

        # Check female pronoun inference & fallback without Ban
        trang_s3 = next(m for m in ds["members"] if m["full_name"] == "Lê Quỳnh Trang")
        self.assertEqual(trang_s3["pronoun"], "chị")
        trang_post = generate_birthday_posts(trang_s3)["standard"]
        self.assertIn("CÔ GÁI NHÀ ĐỐI NGOẠI!!!", trang_post)
        self.assertIn("HAPPY BIRTHDAY CHỊ LÊ QUỲNH TRANG!", trang_post)

        # Check Gmail hint extraction for missing DOB (trangpham2808@gmail.com -> 28/08)
        hoai_trang = next(m for m in ds["members"] if m["full_name"] == "Phạm Thị Hoài Trang")
        self.assertEqual(hoai_trang["email_dob_hint"], "28/08")

        # Check missing Ban graceful fallback
        dao = next(m for m in ds["members"] if m["full_name"] == "Nguyễn Văn Đạo")
        self.assertIn("Ban", dao["missing_fields"])
        dao_post = generate_birthday_posts(dao)["standard"]
        self.assertIn("CHÀNG TRAI ĐẠI GIA ĐÌNH SGUET!!!", dao_post)
        self.assertIn("– S4 SGUET nhé!", dao_post)

    def test_frontend_dom_and_js_contract(self):
        from pathlib import Path

        html = (Path(__file__).resolve().parent.parent / "app" / "static" / "index.html").read_text(encoding="utf-8")
        required_ids = [
            "syncStatusText", "toast", "statsGrid", "stTotal", "stUpcoming", "stMissDob", "stMissDept", "stHints",
            "tabBtn-upcoming", "tabBtn-missing", "tabBtn-studio", "tabBtn-config",
            "tab-upcoming", "tab-missing", "tab-studio", "tab-config",
            "windowDays", "upcomingList", "searchMember", "missingFilter", "missingTableBody",
            "qgName", "qgGen", "qgPronoun", "qgDept", "qgFb", "qgStyle", "qgOutput",
            "cfgSheetUrl", "sheetFileInput", "cfgTgToken", "tgStatusHint", "cfgTgChats", "cfgWebhook",
            "cfgAdvanceDays", "cfgNotifyTime",
        ]
        for dom_id in required_ids:
            self.assertIn(f'id="{dom_id}"', html, f"Missing DOM id: {dom_id}")

        required_fns = [
            "showToast", "copyText", "switchTab", "loadState", "renderAll", "escapeHtml",
            "renderUpcoming", "switchCardTemplate", "copyCardDraft", "saveQuickPatch",
            "renderMissingTable", "saveRowOverride", "runQuickGen", "updateQuickGenDisplay",
            "saveConfig", "uploadSheetFile", "syncSheet", "triggerNotifyTest",
        ]
        for fn in required_fns:
            self.assertIn(f"function {fn}(", html, f"Missing JS function: {fn}")
        self.assertNotIn("font-mono", html, "Post draft must not use monospace font")


if __name__ == "__main__":
    unittest.main()
