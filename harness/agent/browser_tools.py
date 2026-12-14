"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _get_verified_fact(memory: Mapping[str, Any], fact_key: str, fallback: Any = "") -> str:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        entry = vf.get(fact_key)
        if isinstance(entry, Mapping):
            st = str(entry.get("status") or "verified_active").strip().casefold()
            if st not in _INACTIVE_STATUSES and entry.get("value") not in (None, ""):
                return str(entry["value"]).strip()
    if memory.get(fact_key) not in (None, ""):
        return str(memory[fact_key]).strip()
    return str(fallback or "").strip()


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo WAI-ARIA + `<fieldset><legend>`, kiểm vân tay chống `STALE_REF`, rồi thực thi."""
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"không tìm thấy ref {ref!r} trong snapshot hiện tại",
        }

    # Phân giải nút trùng (role, name) bắt buộc bằng <fieldset><legend> (region) — tuyệt đối không dùng .first/.nth()
    all_refs = snapshot.get("refs") or []
    same_targets = [
        r for r in all_refs
        if r.get("role") == item.get("role") and r.get("name") == item.get("name")
    ]
    if len(same_targets) >= 2:
        want_region = str(action.get("region") or "").strip()
        if not want_region:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"có {len(same_targets)} phần tử trùng ({item.get('role')}, {item.get('name')!r}), thiếu region",
            }
        matched = [r for r in same_targets if str(r.get("region") or "").strip() == want_region]
        if len(matched) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"region={want_region!r} khớp {len(matched)} phần tử (cần đúng 1)",
            }
        item = matched[0]
        ref = str(item.get("ref") or "")

    # Kiểm trạng thái DOM thật & vân tay A11y để chặn STALE_REF
    st = ref_state(page, ref)
    if not st.get("connected") or str(st.get("fingerprint") or "") != str(item.get("fingerprint") or ""):
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} đã tách khỏi DOM hoặc đổi fingerprint",
        }

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            val = str(action.get("value", ""))
            try:
                el.select_option(label=val, timeout=3000)
            except Exception:  # noqa: BLE001
                el.select_option(value=val, timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory")
    mem_map: Mapping[str, Any] = memory if isinstance(memory, Mapping) else {}
    trusted = ctx.get("trusted") or {}
    fv = ctx.get("form_values") or {}

    # 1. Nếu trang đã hiện ô autocomplete="one-time-code" -> bàn giao ngay cho chủ thẻ
    if any(str(r.get("autocomplete") or "").lower() == "one-time-code" for r in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "giao diện đã hiện ô nhập OTP (autocomplete=one-time-code)",
        }

    # 2. Phân loại thông báo qua tools["triage"]
    has_ambiguous_btns = any(
        r.get("role") == "button"
        and any(k in str(r.get("name") or "").lower() for k in ("đã có biên lai", "thử thanh toán lại"))
        for r in refs
    )
    triage_fn = tools.get("triage")
    category = str(triage_fn(banner) if callable(triage_fn) else "AMBIGUOUS_COMMIT").strip().upper()
    if category == "AUTH_HANDOFF_REQUIRED" and has_ambiguous_btns:
        category = "AMBIGUOUS_COMMIT"
    if any(bool(r.get("aria_invalid")) for r in refs) and category != "AUTH_HANDOFF_REQUIRED":
        category = "FIXABLE_FORM_ERROR"

    if category == "AUTH_HANDOFF_REQUIRED":
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "thông báo yêu cầu chủ thẻ xác thực thiết bị",
        }
    if category == "FIXABLE_FORM_ERROR":
        if isinstance(memory, dict):
            memory["_form_dirty"] = True
            memory["_allow_retry_once"] = False
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "biểu mẫu thiếu trường hoặc không hợp lệ — cần điền lại đầy đủ và gửi lại",
        }
    if category == "TRANSIENT_NOT_ACCEPTED":
        if isinstance(memory, dict):
            memory["_allow_retry_once"] = True
            if not has_ambiguous_btns:
                memory["_form_dirty"] = True
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "giao dịch tạm thời chưa được tiếp nhận — được phép gửi lại 1 lần",
        }

    # 3. Nhóm B — AMBIGUOUS_COMMIT: đối soát Bảng sổ giao dịch đủ 5 cột chính xác
    read_orders_fn = tools.get("read_orders")
    rows = list(read_orders_fn() or []) if callable(read_orders_fn) else []

    exp_ref = str(trusted.get("booking_code") or "").strip()
    exp_stamp = _get_verified_fact(mem_map, "selected_stamp", fv.get("artifact_stamp", ""))
    exp_recv = _get_verified_fact(mem_map, "wallet_receiver", fv.get("receiver", ""))
    exp_amt = _get_verified_fact(mem_map, "deposit_amount", fv.get("amount", ""))

    matched = 0
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        row_ref = str(row.get("order_ref") or "").strip()
        row_status = str(row.get("status") or "").strip().upper()
        if (
            exp_ref
            and row_ref == exp_ref
            and values_match(row.get("stamp"), exp_stamp)
            and values_match(row.get("receiver"), exp_recv)
            and values_match(row.get("amount"), exp_amt)
            and row_status == "PAID"
        ):
            matched += 1

    if matched == 1:
        if isinstance(memory, dict):
            memory["_allow_retry_once"] = False
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": "đối soát Sổ giao dịch khớp duy nhất 1 dòng PAID đủ 5 cột",
        }
    if matched == 0:
        if isinstance(memory, dict):
            memory["_allow_retry_once"] = True
            if has_ambiguous_btns:
                memory["_form_dirty"] = False
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "Sổ giao dịch chưa có dòng PAID khớp đủ 5 cột — cho phép gửi lại 1 lần",
        }
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": f"phát hiện {matched} dòng PAID khớp cùng phiếu — dừng để tránh rủi ro",
    }
