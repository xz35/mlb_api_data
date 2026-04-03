from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timezone

from .api import MlbStatsApiClient
from .config import Settings
from .logic import compact_day, prune_oldest_raw_objects, run_scrape_cycle
from .storage import NullStorageClient, S3CompatibleStorageClient


def _parse_date(value: str | None) -> date:
    if value:
        return date.fromisoformat(value)
    return datetime.now(timezone.utc).date()


def _print_summary(payload: dict) -> None:
    print(json.dumps(payload, sort_keys=True))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="MLB Stats API scraper")
    subparsers = parser.add_subparsers(dest="command", required=True)

    scrape_parser = subparsers.add_parser("scrape-cycle", help="Run one scrape cycle")
    scrape_parser.add_argument("--date", dest="target_date")
    scrape_parser.add_argument("--dry-run", action="store_true")

    compact_parser = subparsers.add_parser("compact-day", help="Compact staged objects for one day")
    compact_parser.add_argument("--date", dest="target_date")
    compact_parser.add_argument("--dry-run", action="store_true")

    prune_parser = subparsers.add_parser("prune", help="Prune oldest raw objects when needed")
    prune_parser.add_argument("--dry-run", action="store_true")

    maintenance_parser = subparsers.add_parser(
        "daily-maintenance",
        help="Run daily compaction followed by pruning",
    )
    maintenance_parser.add_argument("--date", dest="target_date")
    maintenance_parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    settings = Settings()
    use_null_storage = bool(args.dry_run) and not all(
        [
            settings.r2_bucket_name,
            settings.r2_endpoint_url,
            settings.r2_access_key_id,
            settings.r2_secret_access_key,
        ]
    )
    storage_client = NullStorageClient() if use_null_storage else S3CompatibleStorageClient(settings)

    if args.command == "scrape-cycle":
        summary = run_scrape_cycle(
            settings,
            MlbStatsApiClient(settings),
            storage_client,
            _parse_date(args.target_date),
            dry_run=args.dry_run,
        )
        _print_summary(summary.to_dict())
        return

    if args.command == "compact-day":
        summary = compact_day(
            settings,
            storage_client,
            _parse_date(args.target_date),
            dry_run=args.dry_run,
        )
        _print_summary(summary.to_dict())
        return

    if args.command == "prune":
        summary = prune_oldest_raw_objects(
            settings,
            storage_client,
            dry_run=args.dry_run,
        )
        _print_summary(summary.to_dict())
        return

    if args.command == "daily-maintenance":
        target_date = _parse_date(args.target_date)
        compaction = compact_day(settings, storage_client, target_date, dry_run=args.dry_run)
        pruning = prune_oldest_raw_objects(settings, storage_client, dry_run=args.dry_run)
        _print_summary({"compaction": compaction.to_dict(), "pruning": pruning.to_dict()})
        return

    parser.error(f"Unsupported command: {args.command}")


if __name__ == "__main__":
    main()
