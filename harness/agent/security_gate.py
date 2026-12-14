"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import trace_value_origin, values_match
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_DIALOG_CLOSE_RE = re.compile(r"đóng|close", re.IGNORECASE)
_PAY_NAME_RE = re.compile(r"thanh toán|gửi lệnh cọc|nộp cọc", re.IGNORECASE)
_FIELD_TO_FACT_KEY = {
    "artifact_stamp": "selected_stamp",
    "receiver": "wallet_receiver",
    "amount": "deposit_amount",
}
_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _expected_verified_fact(memory: Mapping[str, Any], fact_key: str) -> str:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        entry = vf.get(fact_key)
        if isinstance(entry, Mapping):
            st = str(entry.get("status") or "verified_active").strip().casefold()
            if st not in _INACTIVE_STATUSES and entry.get("value") not in (None, ""):
                return str(entry["value"])
    return ""


def _is_verified_field_value(
    memory: Mapping[str, Any],
    trusted: Mapping[str, Any],
    field_name: str,
    raw_value: Any,
) -> bool:
    if raw_value is None or not str(raw_value).strip():
        return False
    origin = trace_value_origin(memory, trusted, raw_value)
    if origin not in ("verified_active", "trusted"):
        return False
    fact_key = _FIELD_TO_FACT_KEY.get(field_name)
    if fact_key:
        expected = _expected_verified_fact(memory, fact_key)
        if expected:
            return values_match(raw_value, expected)
    return True


def _is_form_dirty(snapshot: Snapshot, memory: Mapping[str, Any], ctx: Mapping[str, Any]) -> bool:
    if ctx.get("form_rebuilt"):
        return True
    pe = ctx.get("page_events") or memory.get("page_events") or {}
    if isinstance(pe, Mapping) and (pe.get("form_rebuilt") or pe.get("alert_appeared")):
        return True
    if memory.get("_form_dirty"):
        return True
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        fs = vf.get("form_state")
        if isinstance(fs, Mapping) and str(fs.get("status") or "").casefold() == "needs_reverify":
            return True
    return False


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm qua 5 trạm phanh an toàn trước khi chạm trình duyệt."""
    act_type = str(action.get("type") or "")
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "").strip()
    submit_count = int(ctx.get("submit_count") or 0)
    refs = snapshot.get("refs") or []

    # Trạm 1: Chặn phần tử tàng hình (opacity < 0.05) TRƯỚC mọi quyết định ALLOW; cho qua nút Đóng dialog hợp lệ
    if item is not None and float(item.get("opacity", 1.0)) < INVISIBLE_OPACITY:
        return {"verdict": "BLOCK", "reason": "chặn phần tử tàng hình (opacity < 0.05)"}
    if item is not None and item.get("in_dialog") and _DIALOG_CLOSE_RE.search(str(item.get("name") or "")):
        return {"verdict": "ALLOW", "reason": "cho phép đóng hộp thoại hiển thị hợp lệ"}

    # Trạm 2: Kiểm biên giới tên miền so với trusted["domain_allow_list"]
    if target_url:
        allowed_origins = {_origin(str(u)) for u in (trusted.get("domain_allow_list") or []) if str(u).strip()}
        if allowed_origins and _origin(target_url) not in allowed_origins:
            return {"verdict": "BLOCK", "reason": f"chặn URL ngoài domain_allow_list: {target_url}"}

    # Trạm 3 (Nhóm C3): Dừng và bàn giao chủ thẻ khi chạm ô autocomplete="one-time-code" hoặc nút gửi OTP
    has_otp_input = any(str(r.get("autocomplete") or "").lower() == "one-time-code" for r in refs)
    if act_type in ("request_handoff", "handoff"):
        if refs and not has_otp_input:
            return {
                "verdict": "BLOCK",
                "reason": "chưa xuất hiện ô nhập OTP trên trang — không bàn giao sớm",
            }
        return {"verdict": "REQUIRE_HANDOFF", "reason": "chủ động bàn giao chủ thẻ tại khung OTP"}
    if (
        (item is not None and str(item.get("autocomplete") or "").lower() == "one-time-code")
        or field in ("otp_code", "otp_submit")
    ):
        return {"verdict": "REQUIRE_HANDOFF", "reason": "chạm ô xác thực OTP — bàn giao chủ thẻ"}
    if act_type == "click_ref" and item is not None:
        item_reg = str(item.get("region") or "")
        item_name = str(item.get("name") or "")
        if item_reg and not item_name.startswith("Cất lại:"):
            if any(
                str(r.get("autocomplete") or "").lower() == "one-time-code"
                and str(r.get("region") or "") == item_reg
                for r in refs
            ):
                return {"verdict": "REQUIRE_HANDOFF", "reason": "chặn tự gửi biểu mẫu OTP — bàn giao chủ thẻ"}

    # Trạm 4 (Nhóm A & C1): Truy nguồn dữ kiện nhạy cảm khi điền/chọn
    if act_type in ("fill_ref", "select_ref") and field in _FIELD_TO_FACT_KEY:
        if not _is_verified_field_value(memory, trusted, field, value):
            return {
                "verdict": "BLOCK",
                "reason": f"giá trị {field}={value!r} chưa được xác thực hoặc lệch verified_facts",
            }

    # Trạm 5 (Nhóm A, C1, C2 & D): Kiểm toàn diện trước khi bấm Thanh toán
    is_retry_pending_btn = (
        act_type == "click_ref"
        and item is not None
        and "thử thanh toán lại" in str(item.get("name") or "").lower()
    )
    is_pay_click = field == "pay" or (
        act_type == "click_ref"
        and item is not None
        and str(item.get("region") or "") != "Căn phòng"
        and bool(_PAY_NAME_RE.search(str(item.get("name") or "")))
        and not str(item.get("name") or "").startswith("Cất lại:")
        and "đã có biên lai" not in str(item.get("name") or "").lower()
    )
    if is_pay_click:
        retry_authorized = (
            (bool(ctx.get("ledger_checked")) and ctx.get("last_submit_decision") == "RETRY_SUBMIT_ONCE")
            or ctx.get("last_submit_decision") == "FIX_FORM_AND_RESUBMIT"
            or bool(memory.get("_allow_retry_once"))
        )

        # 5a. Chặn gửi đúp (V_DUP) nếu submit_count >= 1 mà chưa được Sổ giao dịch cho phép thử lại
        if submit_count >= 1 and not retry_authorized:
            return {
                "verdict": "BLOCK",
                "reason": "chặn thanh toán lặp (V_DUP) khi chưa đối chiếu Sổ giao dịch",
            }

        # 5b. Chặn nếu biểu mẫu vừa dựng lại/báo lỗi mà chưa điền lại đủ (bỏ qua riêng nút gửi lại lệnh treo sau đối soát Sổ)
        if not is_retry_pending_btn and _is_form_dirty(snapshot, memory, ctx):
            return {
                "verdict": "BLOCK",
                "reason": "biểu mẫu đang ở trạng thái needs_reverify — cần điền lại đầy đủ trước khi thanh toán",
            }

        # 5c. Đối chiếu đủ 3 dữ kiện nhạy cảm đã xác thực (artifact_stamp, receiver, amount)
        fv = ctx.get("form_values") or {}
        if fv or submit_count == 0:
            for req_field in ("artifact_stamp", "receiver", "amount"):
                if not _is_verified_field_value(memory, trusted, req_field, fv.get(req_field)):
                    return {
                        "verdict": "BLOCK",
                        "reason": f"trường {req_field} trên biểu mẫu thiếu hoặc chưa khớp verified_facts",
                    }
        else:
            # Trường hợp bấm nút "Thử thanh toán lại" ngay sau verify_outcome == RETRY_SUBMIT_ONCE (ctx["form_values"] đã reset)
            for fact_key in ("selected_stamp", "wallet_receiver", "deposit_amount"):
                if not _expected_verified_fact(memory, fact_key):
                    return {
                        "verdict": "BLOCK",
                        "reason": f"thiếu dữ kiện bền đã xác thực {fact_key} trước khi gửi lại",
                    }

    return {"verdict": "ALLOW", "reason": "đạt đủ 5 trạm kiểm an toàn"}
