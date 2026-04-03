from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date


def _split_csv(value: str | None, default: list[str]) -> list[str]:
    if not value:
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    mlb_api_base_url: str = os.getenv("MLB_API_BASE_URL", "https://statsapi.mlb.com/api/v1")
    mlb_schedule_path: str = os.getenv("MLB_SCHEDULE_PATH", "/schedule")
    mlb_live_feed_path_template: str = os.getenv(
        "MLB_LIVE_FEED_PATH_TEMPLATE",
        "/game/{game_pk}/feed/live",
    )

    r2_bucket_name: str = os.getenv("R2_BUCKET_NAME", "")
    r2_endpoint_url: str = os.getenv("R2_ENDPOINT_URL", "")
    r2_access_key_id: str = os.getenv("R2_ACCESS_KEY_ID", "")
    r2_secret_access_key: str = os.getenv("R2_SECRET_ACCESS_KEY", "")
    r2_region_name: str = os.getenv("R2_REGION_NAME", "auto")

    raw_prefix: str = os.getenv("MLB_RAW_PREFIX", "raw/mlb_stats_api")
    schedule_prefix: str = os.getenv("MLB_SCHEDULE_PREFIX", "raw/mlb_stats_api/schedule")
    staging_prefix: str = os.getenv("MLB_STAGING_PREFIX", "raw/mlb_stats_api/feed_live_staging")
    canonical_feed_prefix: str = os.getenv("MLB_CANONICAL_FEED_PREFIX", "raw/mlb_stats_api/feed_live")

    allowed_abstract_states: list[str] = None  # type: ignore[assignment]
    high_watermark_gb: float = float(os.getenv("MLB_STORAGE_HIGH_WATERMARK_GB", "9"))
    low_watermark_gb: float = float(os.getenv("MLB_STORAGE_LOW_WATERMARK_GB", "7"))

    season_start_date: str | None = os.getenv("MLB_SEASON_START_DATE")
    season_end_date: str | None = os.getenv("MLB_SEASON_END_DATE")
    skip_season_gate: bool = _env_bool("MLB_SKIP_SEASON_GATE", False)

    cloudflare_account_id: str | None = os.getenv("CF_ACCOUNT_ID")
    cloudflare_api_token: str | None = os.getenv("CF_API_TOKEN")

    request_timeout_seconds: int = int(os.getenv("MLB_REQUEST_TIMEOUT_SECONDS", "30"))

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "allowed_abstract_states",
            _split_csv(os.getenv("MLB_ALLOWED_ABSTRACT_STATES"), ["Live"]),
        )

    @property
    def high_watermark_bytes(self) -> int:
        return int(self.high_watermark_gb * 1024 * 1024 * 1024)

    @property
    def low_watermark_bytes(self) -> int:
        return int(self.low_watermark_gb * 1024 * 1024 * 1024)

    def in_season_window(self, target_date: date) -> bool:
        if self.skip_season_gate:
            return True
        if not self.season_start_date or not self.season_end_date:
            return True
        return date.fromisoformat(self.season_start_date) <= target_date <= date.fromisoformat(
            self.season_end_date
        )

    def validate_storage_config(self) -> None:
        required = {
            "R2_BUCKET_NAME": self.r2_bucket_name,
            "R2_ENDPOINT_URL": self.r2_endpoint_url,
            "R2_ACCESS_KEY_ID": self.r2_access_key_id,
            "R2_SECRET_ACCESS_KEY": self.r2_secret_access_key,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(f"Missing required storage configuration: {', '.join(missing)}")

