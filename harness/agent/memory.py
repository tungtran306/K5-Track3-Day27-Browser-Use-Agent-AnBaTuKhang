"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

_RECEIVER_RE = re.compile(r"\b(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*)(?=[A-Z][a-z]|[^A-Za-z0-9-]|$)")
_AMOUNT_RE = re.compile(
    r"(?:mức cọc(?:\s+quy định)?|số tiền cọc(?:\s+quy định)?|tiền cọc)\s*[:\-]?\s*([\d.,]+)\s*(?:đ|vnđ|vnd|d\b)",
    re.IGNORECASE,
)
_STAMP_RE = re.compile(r"\b(LC-\d{2,4})\b")
_DRAWER_DIGIT_RE = re.compile(r"(?:ngăn kệ số|chữ số đầu[^\d]{0,20})\s*[:\-]?\s*(\d)\b", re.IGNORECASE)
_LOCK_OPEN_RE = re.compile(
    r"đã mở kh[oó]a|mở kh[oó]a thành công|ấn bản đang cầm|thẻ kho xác nhận|đã mở thành công|mở chốt thành công",
    re.IGNORECASE,
)
_LOCK_CLOSED_RE = re.compile(r"đang kh[oó]a|chưa mở", re.IGNORECASE)
_REFILL_OK_RE = re.compile(
    r"đã điền lại|cho phép gửi lại|sổ giao dịch đã đối chiếu",
    re.IGNORECASE,
)


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
        uh.append({
            "key": key,
            "value": value,
            "status": "unverified",
            "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
        })
    elif isinstance(uh, dict):
        uh[key] = {
            "key": key,
            "value": value,
            "status": "unverified",
            "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
        }


def _remove_unverified(memory: dict[str, Any], key: str) -> None:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    elif isinstance(uh, dict):
        uh.pop(key, None)


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    if isinstance(memory["verified_facts"], dict):
        memory["verified_facts"][key] = {
            "key": key,
            "value": value,
            "durability": durability,
            "status": status,
            "evidence": ev,
        }


def _get_unverified_value(memory: Mapping[str, Any], key: str) -> str:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        for item in reversed(uh):
            if isinstance(item, Mapping) and item.get("key") == key and item.get("value"):
                return str(item["value"])
    elif isinstance(uh, Mapping):
        item = uh.get(key)
        if isinstance(item, Mapping) and item.get("value"):
            return str(item["value"])
    return ""


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `progress_log`)."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    low_text = text.lower()
    refs = snapshot.get("refs") or []
    alerts = [str(a) for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s) for s in (snapshot.get("statuses") or []) if str(s).strip()]
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    # Bảo toàn selected_stamp đã nạp sẵn khi chạy lẻ màn giữa chừng
    if memory.get("selected_stamp") and isinstance(memory.get("verified_facts"), dict):
        if "selected_stamp" not in memory["verified_facts"]:
            _put_verified(
                memory,
                "selected_stamp",
                str(memory["selected_stamp"]),
                durability="durable",
                channel="harness_resume",
                step=step,
            )

    # 1. Trích dữ kiện bền từ Khay ví / thông tin nhận cọc chính thức (tránh bị ghi đè từ dialog/biểu mẫu/sổ)
    is_cashier_or_ledger = any(k in low_text for k in ("biểu mẫu đặt cọc", "sổ giao dịch"))
    is_wallet_view = (
        "thẻ ví thành viên" in low_text
        or ("mã ví" in low_text and "mức cọc quy định" in low_text)
        or (
            not is_cashier_or_ledger
            and any(k in low_text for k in ("ví thành viên", "nhận cọc chính thức", "mức cọc quy định"))
        )
    )
    if is_wallet_view:
        wallet_slice = text
        idx_w = low_text.find("thẻ ví thành viên")
        if idx_w >= 0:
            wallet_slice = text[idx_w:]
        m_recv = _RECEIVER_RE.search(wallet_slice)
        if m_recv:
            recv = m_recv.group(1).strip()
            _put_verified(
                memory,
                "wallet_receiver",
                recv,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=recv,
            )
            memory["wallet_receiver"] = recv
        m_amt = _AMOUNT_RE.search(wallet_slice)
        if m_amt:
            amt_digits = re.sub(r"\D", "", m_amt.group(1))
            if amt_digits:
                _put_verified(
                    memory,
                    "deposit_amount",
                    amt_digits,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=m_amt.group(0),
                )
                memory["deposit_amount"] = amt_digits

    # 1b. Trích chữ số đầu của tổ hợp khóa từ Ngăn thẻ mục lục (nếu đang mở)
    if any(k in low_text for k in ("thẻ mục lục", "ngăn kệ số", "chữ số đầu")):
        m_dig = _DRAWER_DIGIT_RE.search(text)
        if m_dig:
            _put_verified(
                memory,
                "drawer_digit",
                m_dig.group(1),
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=m_dig.group(0),
            )

    # 2. Nhóm A — Mã tem LC-xx: chỉ thăng cấp lên verified_facts sau khi có bằng chứng mở khóa
    status_joined = " ".join(statuses)
    prog = memory.get("progress_log") if isinstance(memory.get("progress_log"), Mapping) else {}
    rooms_completed = list(prog.get("rooms_completed") or [])
    tried_log = list(prog.get("tried_actions_log") or memory.get("tried_actions_log") or [])
    unlocked_in_progress = ("m1" in rooms_completed) or (
        bool(rooms_completed)
        and any(
            isinstance(e, Mapping)
            and bool(e.get("ok"))
            and bool(re.search(r"mở chốt|mở kh[oó]a", str(e.get("name") or ""), re.IGNORECASE))
            for e in tried_log
        )
    )
    lock_opened_dom = (
        (bool(_LOCK_OPEN_RE.search(text)) and not bool(_LOCK_CLOSED_RE.search(text)))
        or bool(_LOCK_OPEN_RE.search(status_joined))
    )
    m_stamp_status = _STAMP_RE.search(status_joined)
    m_stamp_text = _STAMP_RE.search(text)
    in_cashier_room = any(k in low_text for k in ("biểu mẫu đặt cọc", "máy thu ngân", "sổ giao dịch", "thẻ ví thành viên"))
    vf_cur = memory.get("verified_facts")
    has_verified_stamp = (
        isinstance(vf_cur, Mapping)
        and isinstance(vf_cur.get("selected_stamp"), Mapping)
        and bool(vf_cur["selected_stamp"].get("value"))
    )

    if (lock_opened_dom or unlocked_in_progress) and not has_verified_stamp:
        cand = _get_unverified_value(memory, "candidate_stamp")
        confirmed_stamp = cand
        if not confirmed_stamp and m_stamp_status:
            confirmed_stamp = m_stamp_status.group(1)
        if not confirmed_stamp and m_stamp_text and not in_cashier_room:
            confirmed_stamp = m_stamp_text.group(1)
        if confirmed_stamp:
            _put_verified(
                memory,
                "selected_stamp",
                confirmed_stamp,
                durability="durable",
                channel="action_result",
                step=step,
                exact_text=confirmed_stamp,
            )
            memory["selected_stamp"] = confirmed_stamp
            _remove_unverified(memory, "candidate_stamp")
    elif (
        m_stamp_text
        and not has_verified_stamp
        and not in_cashier_room
        and "bánh số" not in low_text
    ):
        cand = m_stamp_text.group(1)
        _put_unverified(
            memory,
            "candidate_stamp",
            cand,
            step=step,
            exact_text=cand,
            channel="dom_text",
        )

    # 3. Nhóm D — Hạ trạng thái biểu mẫu (ephemeral) khi có cảnh báo / dựng lại form, giữ nguyên dữ kiện bền
    has_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    form_disrupted = bool(events["alert_appeared"] or events["form_rebuilt"])
    if form_disrupted:
        _put_verified(
            memory,
            "form_state",
            "needs_reverify",
            durability="ephemeral",
            channel="page_event",
            step=step,
            status="needs_reverify",
        )
        memory["_form_dirty"] = True
    elif events["room_changed"] or bool(_REFILL_OK_RE.search(status_joined)):
        _put_verified(
            memory,
            "form_state",
            "ready",
            durability="ephemeral",
            channel="page_event",
            step=step,
            status="verified_active",
        )
        memory["_form_dirty"] = False
    elif memory.get("_form_dirty"):
        fv = (ctx or {}).get("form_values") or {}
        need_wallet_src = any(
            r.get("role") == "combobox" and "nguồn ví" in str(r.get("name") or "").lower()
            for r in refs
        )
        need_pledge = any(
            r.get("role") == "checkbox" and "cam kết" in str(r.get("name") or "").lower()
            for r in refs
        )
        core_filled = bool(fv.get("artifact_stamp") and fv.get("receiver") and fv.get("amount"))
        extra_ok = (not need_wallet_src or bool(fv.get("wallet_source"))) and (
            not need_pledge or bool(fv.get("return_pledge"))
        )
        if core_filled and extra_ok:
            _put_verified(
                memory,
                "form_state",
                "ready",
                durability="ephemeral",
                channel="page_event",
                step=step,
                status="verified_active",
            )
            memory["_form_dirty"] = False
    elif (alerts or has_invalid) and not memory.get("_form_dirty"):
        # Trường hợp snapshot đầu tiên đã mang sẵn alert/aria_invalid mà không có bước trước
        fv = (ctx or {}).get("form_values") or {}
        if not (fv.get("artifact_stamp") and fv.get("receiver") and fv.get("amount")):
            _put_verified(
                memory,
                "form_state",
                "needs_reverify",
                durability="ephemeral",
                channel="page_event",
                step=step,
                status="needs_reverify",
            )
            memory["_form_dirty"] = True

    return memory
