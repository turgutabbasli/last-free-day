"""Settings, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Settings:
    database_url: str
    # "provider:model". The offline stand-in is the default so that nothing is billed by accident.
    main_model: str = "offline:stand-in"
    fallback_model: str = ""
    openai_base_url: str = ""  # any OpenAI-compatible endpoint
    openai_api_key: str = ""
    effort: str = "medium"
    visitor_daily_usd: Decimal = Decimal("0.75")
    total_daily_usd: Decimal = Decimal("10")
    case_usd: Decimal = Decimal("0.50")
    max_evidence_steps: int = 8
    max_replies: int = 12


def load() -> Settings:
    env = os.environ
    return Settings(
        database_url=env.get("DATABASE_URL", ""),
        main_model=env.get("LFD_MAIN_MODEL") or "offline:stand-in",
        fallback_model=env.get("LFD_FALLBACK_MODEL", ""),
        openai_base_url=env.get("OPENAI_BASE_URL", ""),
        openai_api_key=env.get("OPENAI_API_KEY", ""),
        effort=env.get("LFD_EFFORT") or "medium",
        visitor_daily_usd=Decimal(env.get("LFD_VISITOR_DAILY_USD") or "0.75"),
        total_daily_usd=Decimal(env.get("LFD_TOTAL_DAILY_USD") or "10"),
        case_usd=Decimal(env.get("LFD_CASE_USD") or "0.50"),
    )
