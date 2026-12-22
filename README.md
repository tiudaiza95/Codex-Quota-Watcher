# Codex Quota Watcher

Công cụ Windows giúp tự động theo dõi hạn mức sử dụng (5 giờ & hằng tuần) của **Codex Desktop** (hỗ trợ cả **Antigravity** và cửa sổ tùy chỉnh), đếm ngược chính xác tới mốc hồi quota và tự động gửi lệnh tiếp tục công việc với cơ chế xác minh **Verify-until-Success**.

## Tính năng nổi bật

- **Nguồn kép (Telemetry nội bộ + OCR):**
  - Đọc trực tiếp phần trăm hạn mức 5 giờ / hằng tuần và mốc `resets_at` chính xác tới từng giây từ trạng thái cục bộ `~/.codex` (chỉ đọc `mode=ro` trên `state_5.sqlite` và `rollout-*.jsonl`, không chạm tới `auth.json` hay thông tin đăng nhập).
  - Dự phòng và xác minh giao diện bằng **RapidOCR** (`PrintWindow` + `mss`), hỗ trợ tốt cả tiếng Việt có dấu / mất dấu và tiếng Anh.
- **Tự canh chủ động theo ngưỡng %:**
  - Tùy chỉnh ngay trên UI: `Tắt (0%) | 5% | 10% | 15%`.
  - Khi hạn mức 5 giờ còn `≤ ngưỡng`, app tự hẹn giờ hồi + buffer an toàn rồi đếm ngược sẵn (không hủy nhầm trong thời gian buffer sau `resets_at`).
- **Tự động mở lại Codex khi đến giờ:**
  - Nếu bạn đã tắt Codex trong lúc chờ, đến giờ gửi lệnh tool sẽ tự khởi chạy lại Codex, đợi giao diện sẵn sàng rồi mới kiểm tra và gửi prompt.
- **Cơ chế Verify-until-Success & chống gửi nhầm:**
  - Hỗ trợ chỉ định **Tên đoạn chat mục tiêu** (để trống = dùng đoạn chat đang mở).
  - Nhận diện trạng thái **"Đang mở trong ứng dụng khác"** và tùy chọn tự bấm **Thử lại** để tiếp tục.
  - Hỗ trợ prompt dài 4.000+ ký tự (dán qua clipboard `Ctrl+V` để không lỗi dấu tiếng Việt), tự xác nhận ô nhập liệu đã trống và vùng chat đã chuyển sang xử lý.
- **Smart Display Wake & Chống Sleep Windows:**
  - Giữ máy thức bằng `SetThreadExecutionState` và tùy chọn cho phép tắt màn hình khi chờ.
  - Dùng `GetLastInputInfo` để chỉ đánh thức màn hình khi máy thực sự rỗi (`>= 45s`) hoặc mốc 30s trước giờ hồi.
- **Giao diện iOS 18 Dark Mode + System Tray:**
  - Thiết kế gọn nhẹ tự co giãn vừa màn hình, 4 tab điều hướng: **Trang chủ**, **Prompt**, **Lịch sử** (gồm **Hôm nay / Nhật ký / Chẩn đoán OCR**), **Cài đặt**.
  - Chạy ngầm không hiện cửa sổ CMD bằng `pythonw.exe`.

## Cài đặt nhanh

1. Yêu cầu: Windows 10/11, Python 3.10+.
2. Cài thư viện:
   ```powershell
   pip install -r requirements.txt
   ```
3. Sao chép file cấu hình mẫu:
   ```powershell
   Copy-Item config.example.json config.json
   ```
4. Chạy ứng dụng giao diện:
   - Bấm đúp `start_watcher.bat` (hoặc chạy `pythonw codex_watcher_gui.py`).

## Chế độ dòng lệnh (tùy chọn)

```powershell
# Quét thử 1 lần trên cửa sổ Codex đang mở
python codex_quota_watcher.py --test-once

# Chẩn đoán cây UI Automation
python codex_quota_watcher.py --dump-uia

# Chạy theo dõi CLI ở chế độ dry-run (không gửi phím thật)
python codex_quota_watcher.py --dry-run
```

## Chạy kiểm thử

```powershell
python -m unittest discover -s . -p "test_watcher.py" -v
python codex_watcher_gui.py --smoke-test
```

## Quyền riêng tư & An toàn

- `config.json`, `history.json`, `*.log`, và các tệp cá nhân đã được loại trừ sẵn trong `.gitignore`.
- Chế độ đọc Telemetry chỉ đọc `threads.rollout_path` và trường `rate_limits` (chỉ đọc `mode=ro`), tuyệt đối không đọc `auth.json` hay token xác thực.

## Giấy phép

Phát hành theo giấy phép [MIT](LICENSE).
