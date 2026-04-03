# MLB API Scraper Mini-Project Build Doc

## Status

This plan has been executed. The scraper project now exists in the public repository, scheduled GitHub Actions are configured, the Cloudflare R2 bucket is provisioned, and initial verification has succeeded for schedule upload and daily maintenance. This file remains as the original planning artifact; the finalized repo-safe specification lives under `docs/`, and fuller operating notes live locally under `private_docs/`.

## Summary

Create a separate public repo for a lightweight MLB Stats API scraper that runs every 5 minutes via GitHub Actions, writes compressed raw live-feed data to a private Cloudflare R2 bucket, and maintains a simple storage/retention policy. This main private repo remains the normalization/modeling/evaluation system and consumes the scraped raw data later through a small connector configuration.

The build doc should live in this repo under `docs/`, since it is architecture/spec material rather than runtime code. Recommended path: `docs/mlb_api_scraper_build_spec.md`.

## What The Build Doc Must Specify

### 1. Project purpose and boundaries
- Public scraper repo only fetches and stores raw MLB Stats API data.
- It does not normalize snapshots, build models, write Parquet, or contain trading/model logic.
- This private repo remains responsible for normalization, curated datasets, model training, evaluation, and live scoring.

### 2. Runtime and scheduling
- Use GitHub Actions scheduled workflows.
- Phase 1 cadence: every 5 minutes.
- Trigger only during the MLB season by configuration, not by manual code edits.
- Each run should:
  - fetch the current day schedule
  - identify games worth polling
  - fetch live game feeds for those games
  - upload raw payloads to R2
  - emit structured logs/summary counts

### 3. Data captured
- Capture raw MLB Stats API schedule payloads and raw live game-feed payloads.
- Store raw data only; no normalized or curated outputs in the scraper repo.
- Use compressed JSON lines for game-feed history.
- Recommended object layout:
  - `raw/mlb_stats_api/schedule/YYYY-MM-DD/schedule_YYYY-MM-DD.json.gz`
  - `raw/mlb_stats_api/feed_live/YYYY-MM-DD/game_<gamePk>.jsonl.gz`
- For game feeds, append one envelope per scrape conceptually:
  - scrape timestamp
  - gamePk
  - optional workflow/run metadata
  - raw API payload

### 4. Storage design
- Use Cloudflare R2 as the default object store.
- Use one object per game per official date for live feeds, not one object per scrape.
- Use one object per date for schedules.
- Treat R2 as the system of record for scraper outputs.
- Keep all credentials in GitHub Actions secrets.

### 5. Retention and pruning
- Initial policy: storage-watermark-based pruning.
- If total stored raw data exceeds `9 GB`, delete oldest raw objects until storage drops below `7 GB`.
- Prune only raw scraper data, never downstream modeling assets.
- Add age-based retention later after real usage is known.
- Default future direction: consider a rolling `90-day` window once usage is measured.

### 6. Repo interfaces and outputs
- The scraper repo should expose a minimal configuration surface:
  - R2 bucket name
  - R2 endpoint/account info
  - scrape cadence assumptions
  - include/exclude game statuses to poll
  - pruning thresholds
- The main private repo should later consume the data through one documented connector/config section:
  - bucket/provider
  - prefix layout
  - auth method
  - naming conventions
- No shared package is required initially; keep coupling documentation-first.

## Important Interface Decisions

- Public scraper repo output contract:
  - raw schedule object per day
  - append-style raw feed history per game/day
  - stable bucket key naming convention
  - gzip-compressed JSON payload storage
- Private main repo connector contract:
  - read-only access to the bucket/prefix
  - documented raw object naming scheme
  - optional env vars for provider, bucket, endpoint, and credentials
- Do not introduce normalized snapshot schemas into the scraper repo.
- Do not depend on GitHub artifacts or repo commits as durable storage.

## Build Doc Sections To Include

1. Goal and non-goals
2. High-level architecture
3. Why separate public scraper repo vs private modeling repo
4. Why R2 was chosen over GitHub storage, local desktop writes, and B2
5. Object storage layout and payload envelope format
6. GitHub Actions workflow design
7. Pruning and retention behavior
8. Secrets/configuration required
9. Failure modes and observability
10. Handoff notes for the private modeling repo connector

## Test Plan The Build Doc Should Require

- Unit tests for schedule filtering and object-key generation.
- Unit tests for payload envelope formatting and gzip serialization.
- Unit tests for pruning selection logic at `>9 GB`.
- Integration-style test for one scrape cycle with mocked MLB API responses and mocked R2 client.
- Dry-run mode that logs intended uploads/deletes without writing.
- Acceptance scenario:
  - scheduled run fetches today’s schedule
  - uploads today’s schedule object
  - uploads/appends raw feed data for active games
  - reports counts for fetched games, skipped games, uploaded objects, and pruned objects

## Assumptions and Defaults

- Build doc will be stored under `docs/` in this private repo, not created elsewhere.
- Cloud provider default is Cloudflare R2.
- Cadence default is every 5 minutes.
- Raw storage default is gzip-compressed JSON/JSONL, not Parquet.
- Scraper repo stores only raw data.
- This private repo later needs only one connector config plus documentation to locate/read the raw bucket data.
- The connector in the private repo is a read path into the bucket, not a code-level dependency on the scraper repo.

## Answer To The Connector Question

Yes, your understanding is correct. Once the scraper project exists, this private project only needs:
- a small connector configuration for where the raw data lives and how it is named
- brief documentation of the bucket/prefix layout and auth expectations

That connector can be as simple as environment/config values plus one short data-source README in the private repo.
