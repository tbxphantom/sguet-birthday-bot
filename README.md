# SGUET Birthday Bot & Content Studio

Hệ thống tự động đọc danh sách **Gia Phả SGUET** (Google Sheet hoặc upload `.xlsx`/`.csv`), rà soát thông tin còn thiếu (`Ngày sinh`, `Ban`, `Link Facebook`, gợi ý ngày sinh từ `Gmail`) và tự động bắn thông báo kèm **content gợi ý chúc sinh nhật chuẩn văn phong SGUET** trước `2–3 ngày` qua Telegram Bot / Webhook + Web Dashboard.

## Chạy local
```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
