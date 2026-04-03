from __future__ import annotations

import gzip
import io
import json
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone

from .api import MlbStatsApiClient
from .config import Settings
from .storage import ObjectInfo, StorageClient


def schedule_key(settings: Settings, target_date: date) -> str:
    return f"{settings.schedule_prefix}/{target_date.isoformat()}/schedule_{target_date.isoformat()}.json.gz"


def staging_key(settings: Settings, target_date: date, game_pk: int, scrape_time: datetime, run_id: str) -> str:
    timestamp = scrape_time.strftime("%Y%m%dT%H%M%SZ")
    return (
        f"{settings.staging_prefix}/{target_date.isoformat()}/"
        f"game_{game_pk}/{timestamp}_{run_id}.json.gz"
    )


def canonical_game_key(settings: Settings, target_date: date, game_pk: int) -> str:
    return f"{settings.canonical_feed_prefix}/{target_date.isoformat()}/game_{game_pk}.jsonl.gz"


def gzip_json(payload: dict) -> bytes:
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb") as gz_file:
        gz_file.write(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return buffer.getvalue()


def gzip_json_lines(payloads: list[dict]) -> bytes:
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb") as gz_file:
        for payload in payloads:
            gz_file.write(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
            gz_file.write(b"\n")
    return buffer.getvalue()


def gunzip_json(payload: bytes) -> dict:
    return json.loads(gzip.decompress(payload).decode("utf-8"))


def gunzip_json_lines(payload: bytes) -> list[dict]:
    lines = gzip.decompress(payload).decode("utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def iter_schedule_games(schedule_payload: dict) -> list[dict]:
    games: list[dict] = []
    for date_entry in schedule_payload.get("dates", []):
        games.extend(date_entry.get("games", []))
    return games


def is_game_live(game: dict, settings: Settings) -> bool:
    abstract_state = game.get("status", {}).get("abstractGameState")
    return abstract_state in settings.allowed_abstract_states


def build_feed_envelope(
    scrape_time: datetime,
    run_id: str,
    game_pk: int,
    source_url: str,
    payload: dict,
) -> dict:
    return {
        "scrape_timestamp": scrape_time.astimezone(timezone.utc).isoformat(),
        "run_id": run_id,
        "game_pk": game_pk,
        "source_url": source_url,
        "payload": payload,
    }


def current_run_id() -> str:
    return uuid.uuid4().hex


@dataclass
class ScrapeSummary:
    target_date: str
    run_id: str
    season_gate_open: bool
    schedule_uploaded: bool
    games_considered: int
    games_polled: int
    games_skipped: int
    live_uploads: int
    live_failures: int
    dry_run: bool

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def run_scrape_cycle(
    settings: Settings,
    api_client: MlbStatsApiClient,
    storage_client: StorageClient,
    target_date: date,
    dry_run: bool = False,
    scrape_time: datetime | None = None,
    run_id: str | None = None,
) -> ScrapeSummary:
    scrape_time = scrape_time or datetime.now(timezone.utc)
    run_id = run_id or current_run_id()
    season_gate_open = settings.in_season_window(target_date)

    schedule_payload = api_client.fetch_schedule(target_date)
    has_games = bool(iter_schedule_games(schedule_payload))
    if not season_gate_open and not has_games:
        return ScrapeSummary(
            target_date=target_date.isoformat(),
            run_id=run_id,
            season_gate_open=False,
            schedule_uploaded=False,
            games_considered=0,
            games_polled=0,
            games_skipped=0,
            live_uploads=0,
            live_failures=0,
            dry_run=dry_run,
        )

    storage_client.upload_bytes(
        schedule_key(settings, target_date),
        gzip_json(schedule_payload),
        "application/json",
        dry_run=dry_run,
    )

    games = iter_schedule_games(schedule_payload)
    polled = 0
    skipped = 0
    live_uploads = 0
    live_failures = 0

    for game in games:
        if not is_game_live(game, settings):
            skipped += 1
            continue

        game_pk = int(game["gamePk"])
        source_url = (
            f"{settings.mlb_api_base_url}"
            f"{settings.mlb_live_feed_path_template.format(game_pk=game_pk)}"
        )
        try:
            live_payload = api_client.fetch_live_feed(game_pk)
            envelope = build_feed_envelope(scrape_time, run_id, game_pk, source_url, live_payload)
            storage_client.upload_bytes(
                staging_key(settings, target_date, game_pk, scrape_time, run_id),
                gzip_json(envelope),
                "application/json",
                dry_run=dry_run,
            )
            polled += 1
            live_uploads += 1
        except Exception:
            polled += 1
            live_failures += 1

    return ScrapeSummary(
        target_date=target_date.isoformat(),
        run_id=run_id,
        season_gate_open=True,
        schedule_uploaded=True,
        games_considered=len(games),
        games_polled=polled,
        games_skipped=skipped,
        live_uploads=live_uploads,
        live_failures=live_failures,
        dry_run=dry_run,
    )


@dataclass
class CompactionSummary:
    target_date: str
    games_compacted: int
    staged_objects_read: int
    staged_objects_deleted: int
    dry_run: bool

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def compact_day(
    settings: Settings,
    storage_client: StorageClient,
    target_date: date,
    dry_run: bool = False,
) -> CompactionSummary:
    prefix = f"{settings.staging_prefix}/{target_date.isoformat()}/"
    staged_objects = storage_client.list_objects(prefix)
    grouped: dict[int, list[ObjectInfo]] = defaultdict(list)
    for obj in staged_objects:
        game_part = obj.key.split("/")[-2]
        game_pk = int(game_part.replace("game_", ""))
        grouped[game_pk].append(obj)

    games_compacted = 0
    staged_deleted = 0
    for game_pk, objects in grouped.items():
        envelopes: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for obj in sorted(objects, key=lambda item: item.key):
            envelope = gunzip_json(storage_client.download_bytes(obj.key))
            dedupe_key = (envelope["scrape_timestamp"], envelope["run_id"])
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            envelopes.append(envelope)

        envelopes.sort(key=lambda item: (item["scrape_timestamp"], item["run_id"]))
        storage_client.upload_bytes(
            canonical_game_key(settings, target_date, game_pk),
            gzip_json_lines(envelopes),
            "application/json",
            dry_run=dry_run,
        )
        staged_deleted += storage_client.delete_objects((obj.key for obj in objects), dry_run=dry_run)
        games_compacted += 1

    return CompactionSummary(
        target_date=target_date.isoformat(),
        games_compacted=games_compacted,
        staged_objects_read=len(staged_objects),
        staged_objects_deleted=staged_deleted,
        dry_run=dry_run,
    )


@dataclass
class PruneSummary:
    usage_bytes_before: int
    usage_bytes_after: int
    objects_pruned: int
    bytes_pruned: int
    dry_run: bool
    used_fallback_usage_estimate: bool

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _raw_objects_for_pruning(settings: Settings, storage_client: StorageClient) -> list[ObjectInfo]:
    candidates: list[ObjectInfo] = []
    for prefix in (settings.canonical_feed_prefix, settings.schedule_prefix, settings.staging_prefix):
        candidates.extend(storage_client.list_objects(prefix))
    return sorted(candidates, key=lambda item: item.last_modified)


def prune_oldest_raw_objects(
    settings: Settings,
    storage_client: StorageClient,
    dry_run: bool = False,
) -> PruneSummary:
    usage_before = storage_client.total_usage_bytes()
    used_fallback = usage_before is None
    candidates = _raw_objects_for_pruning(settings, storage_client)
    if usage_before is None:
        usage_before = sum(item.size for item in candidates)

    if usage_before <= settings.high_watermark_bytes:
        return PruneSummary(
            usage_bytes_before=usage_before,
            usage_bytes_after=usage_before,
            objects_pruned=0,
            bytes_pruned=0,
            dry_run=dry_run,
            used_fallback_usage_estimate=used_fallback,
        )

    keys_to_delete: list[str] = []
    bytes_pruned = 0
    projected_usage = usage_before
    for obj in candidates:
        if projected_usage <= settings.low_watermark_bytes:
            break
        keys_to_delete.append(obj.key)
        projected_usage -= obj.size
        bytes_pruned += obj.size

    deleted = storage_client.delete_objects(keys_to_delete, dry_run=dry_run)
    return PruneSummary(
        usage_bytes_before=usage_before,
        usage_bytes_after=projected_usage,
        objects_pruned=deleted,
        bytes_pruned=bytes_pruned,
        dry_run=dry_run,
        used_fallback_usage_estimate=used_fallback,
    )

