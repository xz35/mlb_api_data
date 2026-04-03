# MLB API Scraper

This project captures raw MLB Stats API schedule and live game-feed payloads, stores active-game scrapes as staged gzip-compressed JSON objects in Cloudflare R2, compacts those staged objects into one canonical per-game/day `jsonl.gz` object, and prunes old raw scraper objects when storage exceeds configured thresholds.

The repo is intentionally raw-data only. It does not normalize game snapshots, build parquet datasets, or include modeling logic.

## Current Status

The project is implemented and deployed to GitHub Actions. Initial end-to-end verification has succeeded for:

- scheduled/manual scrape execution
- schedule upload to Cloudflare R2
- daily compaction/pruning workflow execution

Live staged feed objects and canonical compacted game archives will begin appearing once games are in the `Live` state during the configured season window.

## What It Does

- Fetches the current MLB schedule for a target date.
- Overwrites one daily raw schedule object in R2.
- Polls games only after first pitch and stops once games are final.
- Writes one staged raw object per scrape for each active game.
- Compacts staged feed objects once per day into one canonical `game_<gamePk>.jsonl.gz`.
- Deletes staged objects after successful compaction.
- Prunes oldest raw scraper objects once per day when R2 usage crosses the configured watermark.
- Supports local dry-run execution and GitHub Actions scheduling.

## Quick Start

1. Create a virtual environment and install dependencies.
2. Set the required environment variables shown below.
3. Run `python -m mlb_api_scraper.cli scrape-cycle --date YYYY-MM-DD --dry-run` to verify configuration without writing data.

### Local Development Environment

This project uses a local Python virtual environment at [`.venv`](C:/Users/xiaoy/PROJECTS/mlb_api/.venv) for development and testing. The virtual environment is local-only and is not used by GitHub Actions.

For each new PowerShell session used for local testing or development:

```powershell
cd C:\Users\xiaoy\PROJECTS\mlb_api
.\.venv\Scripts\Activate.ps1
```

After activation, `python` and `pip` should resolve to the interpreter and packages under [`.venv`](C:/Users/xiaoy/PROJECTS/mlb_api/.venv). GitHub Actions creates its own fresh environment on every run and installs the project there separately.

## Required Environment Variables

- `MLB_API_BASE_URL`
- `R2_BUCKET_NAME`
- `R2_ENDPOINT_URL`
- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`

## Optional Environment Variables

- `MLB_SCHEDULE_PATH`
- `MLB_LIVE_FEED_PATH_TEMPLATE`
- `MLB_ALLOWED_ABSTRACT_STATES`
- `MLB_STORAGE_HIGH_WATERMARK_GB`
- `MLB_STORAGE_LOW_WATERMARK_GB`
- `MLB_SEASON_START_DATE`
- `MLB_SEASON_END_DATE`
- `CF_ACCOUNT_ID`
- `CF_API_TOKEN`

## Commands

- `python -m mlb_api_scraper.cli scrape-cycle`
- `python -m mlb_api_scraper.cli compact-day --date YYYY-MM-DD`
- `python -m mlb_api_scraper.cli prune`
- `python -m mlb_api_scraper.cli daily-maintenance --date YYYY-MM-DD`

Repo-safe build details live in [docs/mlb_api_scraper_build_spec.md](/Users/xiaoy/PROJECTS/mlb_api/docs/mlb_api_scraper_build_spec.md). More detailed operating documentation is intentionally kept in a local-only path excluded by `.gitignore`.
