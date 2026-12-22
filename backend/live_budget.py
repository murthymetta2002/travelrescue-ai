"""Process-local budget for optional, explicitly requested model calls."""

from __future__ import annotations

import os
from threading import Lock

from dotenv import load_dotenv

from .llm import provider_configs


class LiveBudget:
    def __init__(self, limit: int = 40):
        if limit < 0:
            raise ValueError("Model request limit must be nonnegative.")
        self.limit = limit
        self.used = 0
        self.lock = Lock()

    def status(self) -> dict:
        configs = provider_configs()
        config = configs[0]
        with self.lock:
            return {
                "api_key_configured": any(item.key for item in configs),
                "provider": config.provider,
                "model": config.model,
                "fallback_provider": configs[1].provider if len(configs) > 1 else None,
                "fallback_model": configs[1].model if len(configs) > 1 else None,
                "remaining_calls": self.limit - self.used,
            }

    def reserve(self, requested: bool) -> tuple[bool, str | None]:
        if not requested:
            return False, None
        if not any(config.key for config in provider_configs()):
            return False, "Live AI requires an API key. Offline mode was used."
        with self.lock:
            if self.used >= self.limit:
                return (
                    False,
                    "This server's live request budget is exhausted. Offline mode was used.",
                )
            self.used += 1
        return True, None


load_dotenv()
live_budget = LiveBudget(int(os.environ.get("TRAVELRESCUE_LIVE_REQUEST_LIMIT", "40")))
