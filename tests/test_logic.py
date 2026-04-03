from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from mlb_api_scraper.config import Settings
from mlb_api_scraper.logic import (
    build_feed_envelope,
    canonical_game_key,
    compact_day,
    gzip_json,
    gunzip_json_lines,
    is_game_live,
    prune_oldest_raw_objects,
    run_scrape_cycle,
    schedule_key,
    staging_key,
)
from mlb_api_scraper.storage import ObjectInfo, StorageClient


class FakeStorageClient(StorageClient):
    def __init__(self, initial_objects: dict[str, bytes] | None = None) -> None:
        self.objects = initial_objects or {}
        self.deleted_keys: list[str] = []
        self.object_times: dict[str, datetime] = {}
        now = datetime(2026, 4, 3, tzinfo=timezone.utc)
        for index, key in enumerate(self.objects):
            self.object_times[key] = now + timedelta(minutes=index)
        self._usage_bytes: int | None = None

    def upload_bytes(self, key: str, payload: bytes, content_type: str, dry_run: bool = False) -> None:
        if not dry_run:
            self.objects[key] = payload
            self.object_times[key] = datetime.now(timezone.utc)

    def download_bytes(self, key: str) -> bytes:
        return self.objects[key]

    def list_objects(self, prefix: str) -> list[ObjectInfo]:
        keys = [key for key in self.objects if key.startswith(prefix)]
        return [
            ObjectInfo(key=key, size=len(self.objects[key]), last_modified=self.object_times[key])
            for key in sorted(keys)
        ]

    def delete_objects(self, keys, dry_run: bool = False) -> int:
        key_list = list(keys)
        self.deleted_keys.extend(key_list)
        if not dry_run:
            for key in key_list:
                self.objects.pop(key, None)
                self.object_times.pop(key, None)
        return len(key_list)

    def total_usage_bytes(self) -> int | None:
        return self._usage_bytes


class FakeApiClient:
    def __init__(self, schedule_payload: dict, live_payloads: dict[int, dict]) -> None:
        self.schedule_payload = schedule_payload
        self.live_payloads = live_payloads

    def fetch_schedule(self, target_date: date) -> dict:
        return self.schedule_payload

    def fetch_live_feed(self, game_pk: int) -> dict:
        return self.live_payloads[game_pk]


def make_settings() -> Settings:
    return replace(
        Settings(),
        allowed_abstract_states=["Live"],
        season_start_date=None,
        season_end_date=None,
        schedule_prefix="raw/mlb_stats_api/schedule",
        staging_prefix="raw/mlb_stats_api/feed_live_staging",
        canonical_feed_prefix="raw/mlb_stats_api/feed_live",
        high_watermark_gb=9,
        low_watermark_gb=7,
    )


def test_game_filter_only_polls_live_games() -> None:
    settings = make_settings()
    assert is_game_live({"status": {"abstractGameState": "Live"}}, settings) is True
    assert is_game_live({"status": {"abstractGameState": "Final"}}, settings) is False


def test_key_generation_is_stable() -> None:
    settings = make_settings()
    target_date = date(2026, 4, 3)
    scrape_time = datetime(2026, 4, 3, 12, 5, tzinfo=timezone.utc)
    assert schedule_key(settings, target_date) == "raw/mlb_stats_api/schedule/2026-04-03/schedule_2026-04-03.json.gz"
    assert (
        staging_key(settings, target_date, 123, scrape_time, "run1")
        == "raw/mlb_stats_api/feed_live_staging/2026-04-03/game_123/20260403T120500Z_run1.json.gz"
    )
    assert canonical_game_key(settings, target_date, 123) == "raw/mlb_stats_api/feed_live/2026-04-03/game_123.jsonl.gz"


def test_envelope_contains_required_metadata() -> None:
    scrape_time = datetime(2026, 4, 3, 12, 5, tzinfo=timezone.utc)
    envelope = build_feed_envelope(scrape_time, "run1", 123, "https://example.test", {"x": 1})
    assert envelope["scrape_timestamp"] == "2026-04-03T12:05:00+00:00"
    assert envelope["run_id"] == "run1"
    assert envelope["game_pk"] == 123


def test_compaction_dedupes_by_timestamp_and_run_id() -> None:
    settings = make_settings()
    target_date = date(2026, 4, 3)
    envelope_a = build_feed_envelope(
        datetime(2026, 4, 3, 1, 0, tzinfo=timezone.utc),
        "run1",
        123,
        "https://example.test/1",
        {"seq": 1},
    )
    envelope_b = build_feed_envelope(
        datetime(2026, 4, 3, 1, 0, tzinfo=timezone.utc),
        "run1",
        123,
        "https://example.test/1",
        {"seq": 99},
    )
    envelope_c = build_feed_envelope(
        datetime(2026, 4, 3, 1, 5, tzinfo=timezone.utc),
        "run2",
        123,
        "https://example.test/2",
        {"seq": 2},
    )
    storage = FakeStorageClient(
        {
            "raw/mlb_stats_api/feed_live_staging/2026-04-03/game_123/20260403T010000Z_run1.json.gz": gzip_json(envelope_a),
            "raw/mlb_stats_api/feed_live_staging/2026-04-03/game_123/20260403T010000Z_run1_dup.json.gz": gzip_json(envelope_b),
            "raw/mlb_stats_api/feed_live_staging/2026-04-03/game_123/20260403T010500Z_run2.json.gz": gzip_json(envelope_c),
        }
    )
    summary = compact_day(settings, storage, target_date)
    lines = gunzip_json_lines(storage.objects["raw/mlb_stats_api/feed_live/2026-04-03/game_123.jsonl.gz"])
    assert summary.games_compacted == 1
    assert len(lines) == 2
    assert summary.staged_objects_deleted == 3


def test_pruning_selects_oldest_objects_when_usage_exceeds_watermark() -> None:
    settings = replace(
        make_settings(),
        high_watermark_gb=9 / (1024 * 1024),
        low_watermark_gb=7 / (1024 * 1024),
    )
    old = datetime(2026, 4, 1, tzinfo=timezone.utc)
    new = datetime(2026, 4, 2, tzinfo=timezone.utc)
    storage = FakeStorageClient(
        {
            "raw/mlb_stats_api/feed_live/2026-04-01/game_1.jsonl.gz": b"x" * 2048,
            "raw/mlb_stats_api/feed_live/2026-04-02/game_2.jsonl.gz": b"x" * 2048,
            "raw/mlb_stats_api/schedule/2026-04-03/schedule_2026-04-03.json.gz": b"x" * 2048,
            "raw/mlb_stats_api/feed_live_staging/2026-04-03/game_3/obj.json.gz": b"x" * 4096,
        }
    )
    storage.object_times = {
        "raw/mlb_stats_api/feed_live/2026-04-01/game_1.jsonl.gz": old,
        "raw/mlb_stats_api/feed_live/2026-04-02/game_2.jsonl.gz": new,
        "raw/mlb_stats_api/schedule/2026-04-03/schedule_2026-04-03.json.gz": new + timedelta(hours=1),
        "raw/mlb_stats_api/feed_live_staging/2026-04-03/game_3/obj.json.gz": new + timedelta(hours=2),
    }
    storage._usage_bytes = 10 * 1024
    summary = prune_oldest_raw_objects(settings, storage)
    assert summary.objects_pruned == 2
    assert summary.usage_bytes_after <= settings.low_watermark_bytes
    assert storage.deleted_keys[:2] == [
        "raw/mlb_stats_api/feed_live/2026-04-01/game_1.jsonl.gz",
        "raw/mlb_stats_api/feed_live/2026-04-02/game_2.jsonl.gz",
    ]


def test_scrape_cycle_uploads_schedule_and_live_games() -> None:
    settings = make_settings()
    target_date = date(2026, 4, 3)
    schedule_payload = {
        "dates": [
            {
                "date": "2026-04-03",
                "games": [
                    {"gamePk": 123, "status": {"abstractGameState": "Live"}},
                    {"gamePk": 124, "status": {"abstractGameState": "Final"}},
                ],
            }
        ]
    }
    api_client = FakeApiClient(schedule_payload, {123: {"gameData": {"pk": 123}}})
    storage = FakeStorageClient()
    summary = run_scrape_cycle(
        settings,
        api_client,
        storage,
        target_date,
        scrape_time=datetime(2026, 4, 3, 12, 5, tzinfo=timezone.utc),
        run_id="run1",
    )
    assert summary.schedule_uploaded is True
    assert summary.games_considered == 2
    assert summary.games_polled == 1
    assert summary.games_skipped == 1
    assert summary.live_uploads == 1
    assert "raw/mlb_stats_api/schedule/2026-04-03/schedule_2026-04-03.json.gz" in storage.objects
    assert any(key.startswith("raw/mlb_stats_api/feed_live_staging/2026-04-03/game_123/") for key in storage.objects)
