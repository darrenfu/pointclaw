# Migration Plan

Last updated: 2026-06-23

## Current Implementation

The review gate has passed for the first local MVP. The implemented build path is:

```bash
python3 docs/credit-card-sqlite/build_wallet_database.py \
  --schema docs/credit-card-sqlite/schema.sql \
  --seed-csv /path/to/output.csv \
  --amex-note "/path/to/Amex Benefit Usage Status 2026-06-21.md" \
  --owner-prefix-map /private/local/path/owner_prefixes.json \
  --output-db /private/local/path/pointclaw.sqlite
```

The output database remains local-only and should not be committed.

## Safety Gate

Before rebuilding or replacing the local database:

- a fresh backup of the source Obsidian folder,
- the current CSV export,
- the current Amex audit note,
- verification queries before Obsidian rendering notes are considered current.

## Source Candidates

Initial source data now comes from:

- a local CSV export for wallet lifecycle seed data,
- the Amex benefit audit note for portal card corrections and benefit status.

Source types:

- CSV wallet lifecycle rows,
- Amex account/card coverage tables,
- per-card benefit status tables,
- benefit-type comparison views,
- spend tracker tables,
- portal blocker / capture coverage notes,
- future official public benefit inventory snapshots.

## Migration Stages

### Stage 1: Empty Schema

1. Create a new local SQLite database:

   ```bash
   sqlite3 pointclaw.sqlite < docs/credit-card-sqlite/schema.sql
   ```

2. Verify all tables and views exist:

   ```sql
   SELECT name, type
   FROM sqlite_master
   WHERE type IN ('table', 'view')
   ORDER BY type, name;
   ```

### Stage 2: CSV Seed

Import the CSV export into:

- `card_source_record`,
- `card_instance`,
- `card_lifecycle_event`.

Deleted CSV rows are recorded as source records but skipped as card instances.

### Stage 3: Amex Correction

Apply the Amex audit note as a correction layer:

- match live Amex portal cards to CSV seed rows,
- fill owner/card-tail details,
- create portal-only cards when no CSV seed match exists,
- record every correction or mismatch in `card_reconciliation_issue`.

### Stage 4: Benefit Status Import

Parse the reviewed Obsidian tables into:

- `capture_run`,
- `card_benefit`,
- `benefit_status_snapshot`,
- `spend_tracker_snapshot`,
- `benefit_note`.

Each import should be idempotent by deterministic IDs derived from:

```text
source_note + account_alias + card_alias + benefit_name + period_label + captured_at
```

### Stage 5: Render Notes

Create Obsidian render notes with `sql` and `sql-chart` blocks from `obsidian-rendering.md`.

The render notes become the human-facing views. The SQLite database remains the source of truth.

### Stage 6: Supervised Automation

Generate `benefit_action_opportunity` rows from unused or partially used benefits.

Do not run benefit redemptions automatically. Any purchase, booking, cancellation, flight change, enrollment, or portal submission must create a `benefit_redemption_attempt` only after explicit user approval.

## Verification Queries

```sql
SELECT COUNT(*) AS live_cards
FROM card_instance
WHERE card_state = 'live';
```

```sql
SELECT status_code, COUNT(*) AS n
FROM v_latest_benefit_status
GROUP BY status_code
ORDER BY n DESC;
```

```sql
SELECT owner_label, card_label, configured_benefits, benefits_with_status
FROM v_capture_coverage
ORDER BY owner_label, card_label;
```

```sql
SELECT priority, opportunity_type, opportunity_state, opportunity_count
FROM v_automation_opportunity_summary
ORDER BY priority, opportunity_type;
```

## Rollback

Because the Obsidian notes are read-only render views, rollback is simple:

1. Disable or remove the render notes.
2. Keep the original Obsidian audit notes untouched.
3. Replace the SQLite DB from backup if the import was wrong.
