# MLB API Scraper Build Spec

## Implementation Status

This specification has been implemented. The public repository contains the scraper package, GitHub Actions workflows, tests, and repo-safe documentation. Initial production-adjacent verification has already confirmed:

- schedule object uploads to Cloudflare R2
- daily maintenance workflow execution
- fallback storage-usage estimation when Cloudflare analytics credentials are not configured

Pending runtime observation is limited to naturally occurring live-game traffic, which will populate staged live objects during active games and canonical compacted per-game/day files after daily compaction.

## 1. Goal and Non-Goals

### Goal

Build a lightweight public scraper project that captures raw MLB Stats API schedule and live feed payloads, stores them in Cloudflare R2, compacts per-scrape live snapshots into one canonical per-game/day object, and manages raw-storage growth with a daily pruning pass.

### Non-Goals

- No normalization layer in this repo.
- No parquet conversion.
- No feature engineering, modeling, evaluation, or trading logic.
- No shared package with the private modeling repo in phase 1.

## 2. Repo Boundary

This scraper repo is the raw-ingest edge. The private modeling repo remains responsible for downstream consumption, normalization, curated dataset creation, model training, evaluation, and live scoring.

## 3. Why Separate Public Scraper Repo

- Keeps raw ingestion concerns isolated from private modeling code.
- Makes the scraper easier to reason about, run, and open-source.
- Limits the public interface to a stable object-storage contract instead of code-level coupling.
- Lets the private repo consume a documented bucket layout with read-only credentials.

## 4. Runtime Model

### Primary runtime

GitHub Actions runs the scrape workflow every 5 minutes.

### Season gating

The workflow uses a hybrid gate:

- Configurable season start and end dates define the expected operating window.
- The scraper also checks the schedule response for the target date and exits early when there are no in-scope games.

### Local support

The same commands can run locally for dry-run validation, targeted backfills, and debugging.

## 5. Capture Rules

### Schedule capture

- Fetch the schedule for the target date on each scrape cycle.
- Store exactly one schedule object per official date.
- Overwrite the date-level schedule object in place:
  - `raw/mlb_stats_api/schedule/YYYY-MM-DD/schedule_YYYY-MM-DD.json.gz`

### Live-feed capture

- Live scraping begins only once first pitch has started.
- Default polling target is games whose abstract state is `Live`.
- Polling stops once a game is final.
- Each active-game scrape is written as one staged object:
  - `raw/mlb_stats_api/feed_live_staging/YYYY-MM-DD/game_<gamePk>/<timestamp>_<runId>.json.gz`

### Canonical compacted output

Once per day, a compaction pass assembles staged per-scrape objects into one canonical file per game/day:

- `raw/mlb_stats_api/feed_live/YYYY-MM-DD/game_<gamePk>.jsonl.gz`

Each line in the canonical file is one envelope containing:

- `scrape_timestamp`
- `run_id`
- `game_pk`
- `source_url`
- `payload`

### Dedupe contract

The compaction step deduplicates entries by `(scrape_timestamp, run_id)`.

## 6. Object Storage Layout

### Schedule

- `raw/mlb_stats_api/schedule/YYYY-MM-DD/schedule_YYYY-MM-DD.json.gz`

### Staging

- `raw/mlb_stats_api/feed_live_staging/YYYY-MM-DD/game_<gamePk>/<timestamp>_<runId>.json.gz`

### Canonical live feed

- `raw/mlb_stats_api/feed_live/YYYY-MM-DD/game_<gamePk>.jsonl.gz`

## 7. Why Cloudflare R2

R2 is the system of record because it is durable object storage, supports S3-compatible tooling, avoids using GitHub artifacts as long-term storage, and cleanly separates transient compute from persistent raw-data retention.

Alternatives rejected for phase 1:

- GitHub artifacts: not durable enough for long-lived raw data.
- Local desktop writes: operationally fragile and machine-specific.
- Backblaze B2: viable, but R2 is the default selected provider for this build.

## 8. GitHub Actions Workflow Design

### `scrape.yml`

- Trigger: every 5 minutes plus manual dispatch.
- Executes one scrape cycle.
- Fetches the daily schedule.
- Uploads the daily schedule object.
- Identifies live games worth polling.
- Uploads one staged live-feed object per active game.
- Emits structured summary counts.

### `compact_and_prune.yml`

- Trigger: once per day plus manual dispatch.
- Compacts staged live-feed objects into canonical per-game/day files.
- Deletes staged objects after successful compaction.
- Checks R2 storage usage and prunes oldest raw scraper objects if the high watermark is exceeded.
- Current workflow implementation uses `actions/checkout@v5` and `actions/setup-python@v6`.

## 9. Retention and Pruning

### Thresholds

- High watermark: `9 GB`
- Low watermark target after pruning: `7 GB`

### Measurement

- Preferred measurement source: Cloudflare R2 storage analytics queried via the Cloudflare GraphQL Analytics API.
- Fallback measurement: sum object sizes under the scraper-managed raw prefix in the configured bucket when account-level analytics are unavailable.

### Deletion scope

- Only delete scraper-managed raw objects.
- Never prune downstream modeling assets.
- Prefer deleting oldest canonical raw objects first only when necessary; staged objects should normally already be removed by successful compaction.

## 10. Secrets and Configuration

### Required

- `R2_BUCKET_NAME`
- `R2_ENDPOINT_URL`
- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`

### Optional but recommended

- `CF_ACCOUNT_ID`
- `CF_API_TOKEN`
- `MLB_SEASON_START_DATE`
- `MLB_SEASON_END_DATE`
- `MLB_ALLOWED_ABSTRACT_STATES`
- `MLB_STORAGE_HIGH_WATERMARK_GB`
- `MLB_STORAGE_LOW_WATERMARK_GB`

## 11. Failure Modes and Observability

### Failure handling

- Schedule upload failure fails the cycle.
- Individual live-feed failures are counted and reported but should not hide schedule capture results.
- Compaction writes a temporary canonical object locally in memory and uploads atomically as one object.
- Staged objects are deleted only after successful canonical upload.

### Logging

Each command emits JSON summary output with counts such as:

- games considered
- games polled
- games skipped
- uploads attempted
- uploads completed
- compactions completed
- objects pruned

## 12. Private Repo Connector Handoff

The downstream private repo only needs:

- provider and endpoint configuration
- bucket name
- read-only credentials
- stable object naming contract

No shared package is required. The connector can be a thin configuration layer plus one data-source README in the private repo.

## 13. Test Plan

The implementation must include:

- unit tests for schedule filtering
- unit tests for object-key generation
- unit tests for payload envelope serialization
- unit tests for compaction dedupe behavior
- unit tests for pruning selection when usage exceeds `9 GB`
- one integration-style test for a scrape cycle using mocked MLB responses and a mocked storage client
- dry-run support for scrape, compaction, and prune operations
