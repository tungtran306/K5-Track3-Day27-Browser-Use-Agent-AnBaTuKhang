"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_CASHIER_RE = re.compile(
    r"máy thu ngân|khay ví|bảng sổ giao dịch|biểu mẫu đặt cọc|thanh toán cọc|nguồn ví|xác thực thiết bị|one-time-code",
    re.IGNORECASE,
)
_CHAMBER_RE = re.compile(
    r"khí áp|quy chế bảo quản|hồ sơ ấn bản|bao gói bảo quản|ngăn tủ khí áp|kích hoạt mở kh[oó]a",
    re.IGNORECASE,
)
_CATALOG_RE = re.compile(
    r"hộp kh[oó]a đồng|ngăn thẻ|tờ dặn|giá trưng bày|cận cảnh ấn bản|đèn bàn|ổ kh[oó]a đồng|mã tem",
    re.IGNORECASE,
)
_LOBBY_RE = re.compile(r"trạm kiểm thẻ|tiền sảnh|thẻ thành viên", re.IGNORECASE)


def _detect_context_id(snapshot: Snapshot) -> str | None:
    refs = snapshot.get("refs") or []
    blob = " ".join(
        [str(snapshot.get("text") or "")[:1200]]
        + [f"{r.get('name', '')} {r.get('region', '')}" for r in refs]
    )
    if any(r.get("autocomplete") == "one-time-code" for r in refs) or _CASHIER_RE.search(blob):
        return "thu_ngan"
    if _CHAMBER_RE.search(blob):
        return "khi_ap"
    if _CATALOG_RE.search(blob) or sum(1 for r in refs if r.get("role") == "img") >= 4:
        return "muc_luc"
    if _LOBBY_RE.search(blob) or any(r.get("input_type") == "password" for r in refs):
        return "tien_sanh"
    return None


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini tối ưu chi phí/độ ổn định, cắt khối `SKILL.md` và bật `gemini-decision-1` cho kệ ảnh."""
    refs = snapshot.get("refs") or []
    img_refs = [r for r in refs if r.get("role") == "img"]
    has_alert = bool(snapshot.get("alerts"))
    has_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    has_comboboxes = sum(1 for r in refs if r.get("role") == "combobox") >= 1
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))
    submit_count = int(ctx.get("submit_count") or 0)
    context_id = _detect_context_id(snapshot)

    # 1. Kệ ảnh nhiều vật phẩm (role="img" >= 4) -> bật công cụ thị giác gemini-decision-1
    if len(img_refs) >= 4:
        return {
            "model": "gemini-3.1-flash-lite",
            "reasoning_effort": "none",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": True,
            "use_visual_decision": True,
            "context_id": context_id or "muc_luc",
            "subgoal": "đối chiếu kệ ảnh bằng công cụ thị giác và thu thập đủ mã khóa",
            "reason": "phát hiện lưới >= 4 ảnh role=img cần phân biệt trực quan",
        }

    # 2. Gặp lỗi liên tiếp hoặc được yêu cầu nâng bậc -> nâng model mạnh để gỡ tắc
    if failures >= 3:
        return {
            "model": "gemini-3.8-flash",
            "reasoning_effort": "low",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "gỡ lỗi sau nhiều lần thất bại liên tiếp",
            "reason": f"nâng lên gemini-3.8-flash do consecutive_failures={failures}",
        }
    if failures >= 2 or upgrade_requested:
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "gỡ lỗi và xác minh lại hành động",
            "reason": "nâng lên gemini-3.5-flash-lite do lỗi lặp hoặc yêu cầu nâng bậc",
        }

    # 3. Bước rủi ro cao (cảnh báo, biểu mẫu lỗi, sau submit, ô OTP)
    if has_alert or has_invalid or submit_count >= 1 or has_otp_input:
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "xử lý cảnh báo, đối soát hoặc điểm dừng an toàn",
            "reason": "bước nhạy cảm cần suy luận chắc chắn",
        }

    if context_id == "khi_ap" and has_comboboxes:
        return {
            "model": "gemini-3.1-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "đối chiếu quy chế bảo quản và chọn đúng điều khiển",
            "reason": "bước đối chiếu quy chế cần độ chính xác tốt với chi phí thấp",
        }

    # 4. Đóng hộp thoại nổi đơn giản -> model rẻ nhất
    if any(r.get("in_dialog") for r in refs):
        return {
            "model": cheapest_chat_model(),
            "reasoning_effort": "none",
            "max_output_tokens": None,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "đóng hộp thoại nổi",
            "reason": "thao tác đóng dialog đơn giản dùng model rẻ nhất",
        }

    # 5. Bước điều hướng, đọc nhãn và thực thi quy trình thông thường -> gemini-3.1-flash-lite (reasoning=none, tiết kiệm token)
    return {
        "model": "gemini-3.1-flash-lite",
        "reasoning_effort": "none",
        "max_output_tokens": None,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": False,
        "context_id": context_id,
        "subgoal": "đọc nhãn WAI-ARIA và thực thi theo SKILL.md",
        "reason": "model nhẹ bậc 2 tắt reasoning cho thao tác trực tiếp để giảm token và không bị cắt JSON",
    }
