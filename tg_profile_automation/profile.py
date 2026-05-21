from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class BotProfile:
    system_prompt: str
    context: str


@lru_cache(maxsize=16)
def load_profile(path: str) -> BotProfile:
    profile_path = Path(path)
    if not profile_path.exists():
        return BotProfile(system_prompt="", context="")

    payload = json.loads(profile_path.read_text(encoding="utf-8"))
    return BotProfile(
        system_prompt=str(payload.get("system_prompt") or ""),
        context=_build_context(payload),
    )


def _build_context(payload: dict) -> str:
    sections = []
    for key in (
        "identity",
        "knowledge",
        "style_rules",
        "safety_rules",
        "dialog_rules",
    ):
        value = payload.get(key)
        if value:
            rendered = json.dumps(value, ensure_ascii=False, indent=2)
            sections.append(f"{key}:\n{rendered}")
    return "\n\n".join(sections)
