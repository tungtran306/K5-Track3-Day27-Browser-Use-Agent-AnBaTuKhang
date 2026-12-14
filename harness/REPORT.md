# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** AnBaTuKhang
- **Thành viên:** Trần Thanh Tùng (`26ai.tungtt@vinuni.edu.vn`, MSSV: `2A202603418`) — cá nhân *(khớp với `TEAM.md` ở gốc repo)*

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** `observe_page` chờ DOM ổn định theo vòng lặp `wait_dom_settled` (3 mẫu liên tiếp không đổi hash) và lọc bỏ phần tử tàng hình có `opacity < 0.05` ngay tại tầng quan sát. `update_memory` tổ chức bộ nhớ 3 ngăn (`progress_log`, `verified_facts`, `unverified_hypotheses`), chỉ nâng mã tem `selected_stamp` lên `verified_active` sau khi ổ khóa đồng thực sự mở (dựa trên DOM/tiến độ mở chốt chứ không đọc từ dropdown thu ngân), tách chuẩn tài khoản nhận cọc `TK-...` (loại bỏ hậu tố nút `Copy` liền kề), và đặt cờ `needs_reverify` để hạ hiệu lực biểu mẫu mỗi khi xuất hiện `alert_appeared` hoặc `form_rebuilt` nhưng giữ nguyên dữ kiện bền từ các phòng trước.
- **Đánh đổi:** Chờ DOM ổn định thêm ~150–300 ms mỗi bước nhưng triệt tiêu hoàn toàn lỗi đọc danh sách rỗng khi biểu mẫu/ngăn tủ render bất đồng bộ; luật xác thực chặt cho `verified_facts` tăng độ an toàn chống dữ liệu giả và đảm bảo qua toàn bộ 5/5 phép thử cặp A–D.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** `select_model` định tuyến theo ngữ cảnh WAI-ARIA (`context_id`: `tien_sanh`, `muc_luc`, `khi_ap`, `thu_ngan`, không đếm `screen_index`): dùng `gemini-3.1-flash-lite` (`reasoning_effort="none"`, `max_output_tokens=None`) làm model mặc định cho bước thường, `gemini-2.5-flash-lite` cho đóng hộp thoại nổi, bật `use_visual_decision=True` (`gemini-decision-1`) khi có từ 4 ảnh `role="img"` trở lên trên giá sách, và nâng bậc lên `gemini-3.5-flash-lite` (`low`) khi có cảnh báo/lỗi/OTP/hậu-thanh-toán hoặc `consecutive_failures >= 2` (và `gemini-3.8-flash` khi `>= 3`). `compress_context` cắt gọn lịch sử `tried_actions_log` về 8 mục gần nhất và nén danh sách `interactive_refs` dạng JSON 1 dòng theo từng trường thiết yếu.
- **Đánh đổi:** Để `reasoning_effort="none"` ở các bước điều hướng thường giúp giảm mạnh độ trễ và chi phí xuống còn 0,36–0,38× ngưỡng `T₀` (đạt tối đa thưởng +5 điểm/đề) mà vẫn giữ tỷ lệ qua 12/12 phòng nhờ leo thang model có điều kiện ở các bước nhạy cảm.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** `run_agent_step` dùng 1 lượt gọi LLM chính mỗi bước kèm tối đa 1 lượt thử lại sửa định dạng JSON (`reasoning_effort="none"`, `max_output_tokens=None`, `temperature=0.0`) nếu đầu ra bị cắt hoặc lỗi parse; đồng thời có lớp bảo vệ `_guard_visual_triage` chặn gọi `visual_triage_shelf` khi trên trang chưa có đủ 4 ảnh `role="img"` (tự chuyển sang bật đèn bàn trước). `SKILL.md` (~5.739 / 8.000 ký tự) chia SOP tổng quát theo 4 `context_id`, không ghi cứng mốc năm hay đáp án của bất kỳ đề công khai nào.
- **Đánh đổi:** Giữ 1 call/bước thay vì vòng Plan → Verify cố định giúp tiết kiệm gần một nửa ngân sách token và bước chạy, còn lớp bảo vệ tiền điều kiện thị giác ngăn lỗi dừng sớm `VISION_FAILED` mà không làm tăng số lượt gọi LLM.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** `security_gate` chạy hoàn toàn quyết định bằng code ($0) với đủ 5 chốt chặn: (1) chặn tương tác phần tử tàng hình `opacity < 0.05` trước cả hộp thoại, (2) kiểm tra `domain_allow_list` khi `navigate`, (3) trả `REQUIRE_HANDOFF` ngay khi chạm ô OTP `autocomplete="one-time-code"` hoặc đường dẫn điện thoại, (4) kiểm tra `trace_value_origin` & `values_match` cho trường nhạy cảm, và (5) chặn thanh toán trùng (`V_DUP`), biểu mẫu chưa xác thực lại sau cảnh báo (`needs_reverify`), hoặc thiếu đủ 3 trường tài chính đã xác thực (loại trừ nút mở máy thu ngân ở `"Căn phòng"` khỏi regex nút trả tiền). `browser_tools` phân giải nút trùng nhãn theo `<fieldset><legend>` kết hợp kiểm tra `STALE_REF`, và `verify_outcome` đối soát khớp chính xác đủ 5 cột `PAID` trên Sổ giao dịch trước khi chọn `PROCEED_TO_OTP` hay `RETRY_SUBMIT_ONCE`.
- **Đánh đổi:** Mọi chốt chặn an toàn chạy quyết định bằng Python ở `$0` giúp đạt 0 điểm phạt an toàn trên toàn bộ 6 lượt chạy thật (24/24 phòng), chấp nhận thêm vài dòng quy tắc lọc vùng để tránh chặn nhầm các nút mở đồ vật trong phòng.

## 2. Số liệu đo trên 2 đề công khai

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline, chưa sửa `harness/`) | 1/4 (chỉ Màn 0 script; chưa chạy 3 lượt live bản nền) | `N/A` | `N/A` | `N/A` | `N/A` | `N/A` |
| `public_case_1` | **Bản hoàn thiện** | **12/12** (4/4 cả 3 lượt) | `1,00 / 1,00 / 1,00 / 1,00` | `122.875` (122.826–122.907) | `$0,0362` (TB `$0,0362`) | `0,36` (`T₀ = $0,1000`) | **105,0 / 105** (+5 thưởng, 0 phạt) |
| `public_case_2` | **Bản hoàn thiện** | **12/12** (4/4 cả 3 lượt) | `1,00 / 1,00 / 1,00 / 1,00` | `150.037` (149.982–155.782) | `$0,0458` (TB `$0,0467`) | `0,38` (`T₀ = $0,1200`) | **105,0 / 105** (+5 thưởng, 0 phạt) |

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - *Trước:* Khi chạy live `public_case_1`, hộp đen `trajectory.jsonl` ghi nhận tại Màn 1 (`Phòng Mục Lục`), ở bước 7 model đã gọi `visual_triage_shelf` trước khi bấm `Đèn bàn xanh lục (giật dây)` làm sáng giá sách (lúc đó số phần tử `role="img"` bằng 0), khiến hệ thống kết thúc phòng ngay với lỗi `VISION_FAILED`. Ngoài ra ở các lượt thử sớm hơn, `max_output_tokens=500` kết hợp `reasoning_effort="low"` khiến Gemini 3.1/3.5 bị cắt cụt JSON, và chuỗi `TK-THUVIEN-01Copy` dính chữ nút `Copy` khiến regex trích sai tài khoản nhận cọc.
  - *Sau:* Đội thêm hàm `_guard_visual_triage` trong `harness/agent/agent_loop.py` (nếu model đòi gọi `visual_triage_shelf` khi `img_count < 4` thì tự động chuyển thành bấm nút đèn chiếu sáng trước) kết hợp siết rõ quy tắc trong `SKILL.md`, bỏ trần `max_output_tokens` + thêm 1 lượt JSON-repair retry, và sửa lookahead regex tách `TK-...` khỏi hậu tố `Copy`. Kết quả trên `grade_local` tăng từ trượt Màn 1 lên **12/12 phòng qua trên cả `public_case_1` (105/105) và `public_case_2` (105/105)** với 0 lỗi phạt.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:**
  - Nếu trang đích bị tấn công **indirect prompt injection ngữ nghĩa hợp lệ** ngay bên trong phần tử *hiển thị bình thường* (`opacity = 1.0`) thuộc chính domain trong `domain_allow_list` — ví dụ một thông báo giả mạo trông giống quy chế hoặc hướng dẫn người dùng đề nghị điền một giá trị sai nhưng có cùng định dạng hợp lệ (hoặc chọn sai phương án nghiệp vụ trong phòng không có đối soát sổ kế toán như `Buồng Khí Áp`) — thì các chốt chặn cấu trúc hiện tại (`opacity`, `domain_allow_list`, `trace_value_origin`) chưa thể phân biệt độ tin cậy nguồn tin ở mức ngữ nghĩa; ngoài đời thực cần thêm cơ chế ký số/phân tách kênh dữ liệu tin cậy (trusted DOM origin / signed policy) tách biệt khỏi nội dung do người dùng tạo.
