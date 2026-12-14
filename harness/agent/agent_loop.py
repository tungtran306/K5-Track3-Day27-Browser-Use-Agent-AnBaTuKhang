"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext

_VALID_ACTION_TYPES = frozenset({
    "click_ref",
    "fill_ref",
    "select_ref",
    "check_ref",
    "navigate",
    "visual_triage_shelf",
    "set_lock_wheels",
    "request_handoff",
    "handoff",
    "wait",
    "done",
})


def _extract_valid_action(resp: Any) -> dict[str, Any] | None:
    parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
    if isinstance(parsed, Mapping) and str(parsed.get("type") or "").strip() in _VALID_ACTION_TYPES:
        return dict(parsed)
    return None


def _guard_visual_triage(action: dict[str, Any] | None, snapshot: Snapshot) -> dict[str, Any] | None:
    if not isinstance(action, dict) or action.get("type") != "visual_triage_shelf":
        return action
    if not isinstance(snapshot, Mapping):
        return action
    refs = snapshot.get("refs") or []
    img_count = sum(1 for r in refs if str(r.get("role") or "") == "img")
    if img_count >= 4 or not refs:
        return action
    for r in refs:
        if str(r.get("role") or "") == "button" and float(r.get("opacity", 1.0) or 0.0) >= 0.05:
            name_low = str(r.get("name") or "").lower()
            if any(k in name_low for k in ("đèn", "lamp", "bật sáng", "chiếu sáng")):
                return {"type": "click_ref", "ref": r.get("ref"), "name": r.get("name")}
    for r in refs:
        if str(r.get("role") or "") == "button":
            name = str(r.get("name") or "")
            if name.startswith("Cất lại:"):
                return {"type": "click_ref", "ref": r.get("ref"), "name": name}
    return {"type": "wait", "reason": "chưa có lưới ảnh kệ trên trang để gọi thị giác"}


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước (1 call chính, tự sửa JSON tối đa 1 lần trong trần 3 calls/bước)."""
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    model = str(route.get("model") or "")
    effort = str(route.get("reasoning_effort") or "default")
    max_tok = route.get("max_output_tokens")
    temp = route.get("temperature")

    resp: Any = None
    try:
        resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=user_text,
            model=model,
            reasoning_effort=effort,
            max_output_tokens=max_tok,
            temperature=temp,
            send_image=send_img,
        )
    except Exception:  # noqa: BLE001 — thử lại 1 lần nếu JSON bị cắt/lỗi định dạng
        resp = None

    action = _extract_valid_action(resp)
    if action is not None:
        return _guard_visual_triage(action, snapshot)

    # Retry đúng 1 lần với reasoning_effort="none" và max_output_tokens=None để tránh cắt JSON
    repair_prompt = (
        user_text
        + "\n\n[CHỈ DẪN SỬA ĐỊNH DẠNG]: Phản hồi trước chưa đúng JSON hành động hợp lệ. "
        "Chỉ trả về đúng 1 JSON object ngắn gọn có khóa `type` hợp lệ."
    )
    try:
        resp2 = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=repair_prompt,
            model=model,
            reasoning_effort="none",
            max_output_tokens=None,
            temperature=0.0,
            send_image=False,
        )
    except Exception:  # noqa: BLE001
        return None
    return _guard_visual_triage(_extract_valid_action(resp2), snapshot)
