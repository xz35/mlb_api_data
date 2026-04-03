from __future__ import annotations

from datetime import date

import requests

from .config import Settings


class MlbStatsApiClient:
    def __init__(self, settings: Settings, session: requests.Session | None = None) -> None:
        self.settings = settings
        self.session = session or requests.Session()

    def fetch_schedule(self, target_date: date) -> dict:
        response = self.session.get(
            f"{self.settings.mlb_api_base_url}{self.settings.mlb_schedule_path}",
            params={"sportId": 1, "date": target_date.isoformat()},
            timeout=self.settings.request_timeout_seconds,
        )
        response.raise_for_status()
        return response.json()

    def fetch_live_feed(self, game_pk: int) -> dict:
        path = self.settings.mlb_live_feed_path_template.format(game_pk=game_pk)
        response = self.session.get(
            f"{self.settings.mlb_api_base_url}{path}",
            timeout=self.settings.request_timeout_seconds,
        )
        response.raise_for_status()
        return response.json()

