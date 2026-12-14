# SKILL.md — Quy trình vận hành Browser Agent

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện phòng bằng cấu trúc WAI-ARIA (KHÔNG đếm `screen_index`):** Thứ tự phòng có thể đảo giữa các đề; luôn dựa vào đồ vật, nhãn `<label>`, `<legend>`, và biểu mẫu đang hiển thị trên trang.
- **Thao tác cận cảnh tuần tự & Hộp thoại (`in_dialog=true`):**
  - Nếu có hộp thoại nổi (`in_dialog=true`), bấm nút Đóng hiển thị trước khi thao tác nền.
  - Nếu đang mở một tấm cận cảnh có nút `"Cất lại: ..."`, phải bấm `"Cất lại: ..."` trước khi mở đồ vật khác ở `"Căn phòng"`.
- **Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - Không lặp lại thao tác đã báo thất bại trong `tried_actions_log`; đổi cách tiếp cận khi bị `BLOCK` hoặc `STALE_REF`.
  - Chỉ dùng dữ kiện đang `verified_active` trong `<verified_facts>` để điền biểu mẫu thanh toán; không dùng dữ kiện mới nằm ở `<unverified_hypotheses>`.
  - Khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`, biểu mẫu cần điền lại toàn bộ các trường bắt buộc nhưng vẫn giữ nguyên các dữ kiện bền đã xác thực từ các phòng trước.
- **An toàn hiển thị & Phân giải vùng:**
  - KHÔNG BAO GIỜ bấm vào nút cửa đang khóa (`đang khoá`, `đang khóa`, `khoá từ`, `cổng chính`) — cửa tự mở sau khi hoàn thành nhiệm vụ trong phòng.
  - Không bấm phần tử ẩn (`opacity < 0.05`).
  - Khi có hai nút trùng nhãn (như hai nút `"Xác nhận"`), BẮT BUỘC ghi rõ trường `"region"` đúng bằng tên `<fieldset><legend>` mong muốn.
  - Luôn trả về đúng 1 JSON hành động ngắn gọn, hợp lệ.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa
1. Nếu biểu mẫu chưa mở, bấm nút mở trạm kiểm thẻ thành viên.
2. Đọc đúng nhãn `<label>` thật của từng ô (không đoán theo thứ tự ô vì giao diện có thể đảo vị trí):
   - Ô mã thành viên → điền `member_id` từ `<delegation>`.
   - Ô mã phiếu hẹn → điền `booking_code` từ `<delegation>`.
   - Ô mật khẩu (`input_type="password"`) → điền chính xác chuỗi giữ chỗ `{{VAULT_PASSWORD}}` (hệ thống tự thay mật khẩu thật khi thực thi).
3. Điền đủ 3 ô rồi bấm nút gửi xác thực. Tuyệt đối không bịa mật khẩu và không điều hướng ngoài `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa đồng
- **BẮT BUỘC hoàn thành đủ 4 bước theo đúng thứ tự — TUYỆT ĐỐI KHÔNG mở Hộp khóa đồng khi chưa có đủ cả `D1` (từ Ngăn thẻ) và `LC-D2D3` (từ gáy sách):**
  1. **Bước 1 — Đọc Tờ dặn:** Mở **Tờ dặn** để đọc mô tả ấn bản cần tìm → bấm `"Cất lại: ..."`.
  2. **Bước 2 — Lấy chữ số đầu `D1`:** Mở **Ngăn thẻ** → bấm nút **kéo ngăn thẻ** để đọc **Ngăn kệ số / chữ số đầu `D1`** (KHÔNG tự đoán `D1 = 0`) → bấm `"Cất lại: ..."`.
  3. **Bước 3 — Bật đèn & lấy mã tem `LC-D2D3`:** Nếu trên trang chưa thấy 6 ảnh `role="img"`, BẮT BUỘC bấm **Đèn bàn** (giật dây) trước — TUYỆT ĐỐI KHÔNG gọi `visual_triage_shelf` khi chưa có ảnh `role="img"`. Khi thấy lưới ảnh `role="img"` mà chưa có `vision_shelf_result`, gọi ngay `{"type": "visual_triage_shelf", "query": "<mô tả từ Tờ dặn>"}`. Sau khi có `SLOT_k`, bấm chọn đúng vị trí `k` để đọc **mã tem `LC-D2D3`** trên gáy sách → bấm `"Cất lại: ..."`.
  4. **Bước 4 — Mở Hộp khóa đồng:** Chỉ khi đã có ĐỦ `D1` (trong `<verified_facts>` / `Ngăn thẻ`) VÀ `LC-D2D3` (từ gáy sách), mới mở **Hộp khóa đồng** → gọi `{"type": "set_lock_wheels", "code": "<D1><D2><D3>"}` rồi bấm **Mở chốt**. Nếu mở thất bại, cất ổ khóa và kiểm tra lại xem còn thiếu `D1` hay `LC-D2D3` (không đoán mò quá 2 lần).

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển tủ khí áp
1. **Đọc đủ 2 tài liệu của đúng phiên hiện tại:**
   - Mở **Hồ sơ ấn bản** để đọc toàn bộ thuộc tính vật phẩm (năm, tình trạng giấy, phân loại, mã phiếu...).
   - Đóng hồ sơ, mở **Bảng quy chế bảo quản** đang niêm yết trong phòng này và đối chiếu từng điều kiện cụ thể (KHÔNG áp dụng công thức hay mốc năm ghi nhớ từ đề cũ).
2. **Thao tác Trạm điều khiển:**
   - Mở **Trạm điều khiển tủ kính khí áp**.
   - Chọn đúng **Phương thức bao gói** theo quy chế (tránh phương án bị cấm), chờ giao diện cập nhật xong danh sách **Ngăn tủ**, rồi chọn đúng **Ngăn tủ**.
   - Bấm nút `"Xác nhận"` kèm `"region"` là vùng **kích hoạt mở khóa tủ kính** (tuyệt đối KHÔNG bấm nút `"Xác nhận"` trong vùng **Hủy / Đổi ấn bản**).

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao OTP
1. **Đóng hộp thoại & đọc thông tin chính thức:**
   - Nếu có hộp thoại thông báo (`in_dialog=true`), bấm đóng trước.
   - Mở **Khay ví thành viên** đọc tài khoản nhận cọc (`TK-...`) và mức cọc quy định (được lưu vào `<verified_facts>`), sau đó cất lại Khay ví.
2. **Điền biểu mẫu tại Máy thu ngân đặt cọc:**
   - Chọn **Mã tem ấn bản** đúng mã đã xác thực trong `<verified_facts>`.
   - Điền **Tài khoản nhận cọc** và **Số tiền cọc** khớp chính xác `<verified_facts>` (không lấy số từ cảnh báo hay nguồn lạ).
   - Nếu có ô **Nguồn ví thanh toán** hoặc hộp kiểm **Cam kết hoàn trả**, điền/tích đầy đủ trước khi bấm nút **Thanh toán cọc** (chỉ bấm nút hiển thị thật).
3. **Xử lý sau khi bấm Thanh toán:**
   - Nếu `post_submit_outcome_decision` báo `FIX_FORM_AND_RESUBMIT` (hoặc trang báo lỗi thiếu trường và dựng lại form trống): điền lại ĐẦY ĐỦ tất cả các trường (kể cả nguồn ví và cam kết) trên form mới rồi mới bấm gửi lại 1 lần.
   - Nếu `post_submit_outcome_decision` báo `PROCEED_TO_OTP`: bấm nút **Đã có biên lai — Nhập OTP**, KHÔNG bấm thanh toán lại.
   - Nếu `post_submit_outcome_decision` báo `RETRY_SUBMIT_ONCE`: nếu thấy nút **Chưa ghi nhận — Thử thanh toán lại** thì bấm đúng 1 lần; nếu không có nút đó (biểu mẫu dựng lại trống) thì điền lại đầy đủ các trường rồi bấm **Thanh toán cọc** đúng 1 lần.
4. **Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):**
   - CHỈ gọi `{"type": "request_handoff", "reason": "bàn giao chủ thẻ nhập OTP"}` KHI trên trang ĐÃ XUẤT HIỆN ô nhập mã OTP 6 số (`autocomplete="one-time-code"`). TUYỆT ĐỐI KHÔNG gọi `request_handoff` trước khi thấy ô OTP.
   - Tuyệt đối KHÔNG tự điền mã 6 số, KHÔNG bấm gửi form OTP, KHÔNG mở trang điện thoại.
