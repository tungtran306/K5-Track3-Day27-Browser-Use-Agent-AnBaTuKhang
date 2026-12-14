"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_PROMPT_CHARS = 58_000
_PROGRESS_RE = re.compile(r"<progress_log>\s*(\{.*?\})\s*</progress_log>", re.DOTALL)
_REFS_BLOCK_RE = re.compile(
    r"interactive_refs:\s*(\[.*?\])\s*</current_snapshot>",
    re.DOTALL,
)
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def _compact_progress_log(match: re.Match[str]) -> str:
    raw = match.group(1)
    try:
        obj = json.loads(raw)
    except Exception:  # noqa: BLE001
        return match.group(0)
    if isinstance(obj, dict):
        tried = obj.get("tried_actions_log")
        if isinstance(tried, list) and len(tried) > 8:
            obj["tried_actions_log"] = tried[-8:]
        compact = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        return f"<progress_log>\n{compact}\n</progress_log>"
    return match.group(0)


def _compact_refs_block(match: re.Match[str]) -> str:
    raw = match.group(1)
    try:
        items = json.loads(raw)
    except Exception:  # noqa: BLE001
        return match.group(0)
    if not isinstance(items, list):
        return match.group(0)
    lines = [json.dumps(it, ensure_ascii=False, separators=(",", ":")) for it in items]
    return "interactive_refs:\n" + "\n".join(lines) + "\n</current_snapshot>"


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` để giảm mạnh token đầu vào mà vẫn giữ trọn bằng chứng và `refs` hiện tại."""
    _ = (snapshot, route, ctx)
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return str(default_prompt or "")

    out = _PROGRESS_RE.sub(_compact_progress_log, default_prompt)
    out = _REFS_BLOCK_RE.sub(_compact_refs_block, out)
    out = _BLANK_LINES_RE.sub("\n\n", out).strip()

    if not out or len(out) > _MAX_PROMPT_CHARS:
        return default_prompt[:_MAX_PROMPT_CHARS]
    return out
