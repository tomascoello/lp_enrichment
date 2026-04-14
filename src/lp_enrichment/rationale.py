from __future__ import annotations

from .schema import RATIONALE_FIELDS


def format_key_evidence_rationale(reasons: dict[str, str]) -> str:
    """Format rationale in the exact AGENTS.md bullet structure."""
    lines: list[str] = []
    for field_name in RATIONALE_FIELDS:
        reason = _ensure_sentence(reasons.get(field_name, "Unclear based on limited public evidence."))
        lines.append(f"* {field_name}: {reason}")
    return "\n".join(lines)


def _ensure_sentence(value: str) -> str:
    text = " ".join((value or "").strip().split())
    if not text:
        return "Unclear based on limited public evidence."
    if text[-1] not in ".!?":
        return f"{text}."
    return text
