# Credit Card SQLite Source Of Truth

Last updated: 2026-06-23

## Purpose

This folder designs and implements a local SQLite source of truth for credit-card lifecycle, benefit usage state, and supervised benefit-redemption opportunities, with Obsidian used as a rendering layer.

The current MVP:

1. Seed card lifecycle data from a local CSV export.
2. Apply Amex portal observations as a correction layer for live Amex cards.
3. Import Amex benefit usage statuses from the reviewed Obsidian audit note.
4. Generate supervised benefit-action opportunities for unused or partially used benefits.
5. Render wallet, reconciliation, benefit, spend-tracker, and automation views in Obsidian.

## Ground Rules

- SQLite is the source of truth.
- Obsidian is a read-mostly rendering surface.
- Do not commit real local database files to this public repository.
- Do not commit login IDs, card numbers, account names, portal screenshots, or raw portal text that could identify the real accounts.
- Keep source capture read-only unless a later task explicitly asks for mutation.
- Treat portal/app observations as evidence, not immediate destructive truth.
- Never auto-spend, book, cancel, change, redeem, enroll, or submit without explicit user confirmation for that specific action.
- Use cents as integers for money. Avoid floats for credit amounts.
- Preserve the raw portal evidence in local-only data, but render concise status views in Obsidian.

## Plugin Choice

Selected plugin: `SQLite DB`

- Obsidian plugin ID: `sqlite-db`
- Upstream repository: `stfrigerio/sqliteDB`
- Current installed release target: `1.0.3`
- Rationale: highest-download option among the reviewed SQLite-oriented Obsidian community plugins, supports local SQLite mode and `sql-chart` chart blocks.

Important behavior:

- The plugin uses one configured database path in settings.
- Query blocks use a YAML-like syntax, not arbitrary inline SQL.
- Good rendering units are SQLite tables or views, then Obsidian blocks choose columns/filter/order.
- Because the plugin includes interactive write components, use only passive `sql` and `sql-chart` code blocks for this workflow unless explicitly approved.

## Proposed File Layout

Local machine only:

```text
<private-local-data-dir>/pointclaw.sqlite
```

Obsidian vault:

```text
Credit Cards/_sqlite/pointclaw.sqlite -> symlink to private local database
Credit Cards/Benefit Views/*.md       -> live query render notes
```

Repository:

```text
docs/credit-card-sqlite/
  README.md
  schema.sql
  build_wallet_database.py
  import_amex_benefit_markdown.py
  obsidian-rendering.md
  migration-plan.md
```

## Implemented Data Flow

```text
CSV export
  -> card_source_record
  -> card_instance + card_lifecycle_event

Amex portal audit note
  -> card_source_record
  -> card_instance corrections + reconciliation issues
  -> benefit_status_snapshot + spend_tracker_snapshot
  -> benefit_action_opportunity

Obsidian
  -> live SQL views only
```

CSV owner-prefix mappings are local-only. Pass them with `--owner-prefix-map`; do not commit the mapping file if it contains real names.

## Automation Philosophy

The end goal is not just a passive card list. The system should help manage:

- every live/closed/product-changed card,
- every recurring benefit and spend tracker,
- every unused or partially used benefit,
- supervised playbooks for benefits that can be used with repeatable workflows.

Examples such as airline-credit redemption or flight-change workflows belong in the automation layer. They should create `benefit_action_opportunity` rows first, then require explicit user confirmation before any `benefit_redemption_attempt` is prepared or submitted.

## Remaining Review Questions

- How should owner aliases be resolved for CSV rows with no owner prefix?
- Which non-Amex issuers should get the next portal correction adapter?
- Which benefit playbooks are safe enough for supervised automation first?
- Should point/mile balances share this DB now, or come later as a separate domain?
