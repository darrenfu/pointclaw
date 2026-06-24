# Credit Card Benefit Schema

Last updated: 2026-06-23

## Entity Model

```mermaid
erDiagram
  account_owner ||--o{ card_instance : owns
  issuer ||--o{ card_product : issues
  card_product ||--o{ card_instance : instantiates
  card_instance ||--o{ card_lifecycle_event : records
  capture_run ||--o{ card_source_record : observes
  card_source_record ||--o{ card_reconciliation_issue : raises
  benefit_category ||--o{ benefit_definition : groups
  benefit_definition ||--o{ card_benefit : offered_as
  card_instance ||--o{ card_benefit : has
  card_benefit ||--o{ benefit_status_snapshot : observed
  card_benefit ||--o{ spend_tracker_snapshot : tracks
  card_benefit ||--o{ benefit_action_opportunity : suggests
  benefit_action_opportunity ||--o{ benefit_redemption_attempt : attempts
  capture_run ||--o{ benefit_status_snapshot : captures
  capture_run ||--o{ spend_tracker_snapshot : captures
  capture_run ||--o{ benefit_note : records
  card_benefit ||--o{ benefit_note : annotates
```

## Core Tables

| Table | Role |
|---|---|
| `account_owner` | Local owner aliases. Keep real names local-only if needed. |
| `issuer` | Card issuers such as Amex, Chase, Citi. |
| `card_product` | Product-level card metadata, independent of a real card. |
| `card_instance` | A live or closed card owned by an account owner. |
| `card_lifecycle_event` | Open, close, product-change, and observation events. |
| `card_source_record` | Raw observed card rows from CSV, portals, or future apps. |
| `card_reconciliation_issue` | Differences between seed data and observations. |
| `benefit_category` | High-level grouping used for Obsidian views. |
| `benefit_definition` | Canonical benefit identity and official structure. |
| `card_benefit` | Join between a real card instance and a benefit definition. |
| `capture_run` | One portal/public/manual capture session. |
| `benefit_status_snapshot` | Per-period usage state captured at a time. |
| `spend_tracker_snapshot` | Threshold/spend-progress trackers. |
| `benefit_note` | Local notes, blockers, and migration comments. |
| `benefit_automation_rule` | Supervised playbook/rule metadata. |
| `benefit_action_opportunity` | Open opportunities generated from unused benefits. |
| `benefit_redemption_attempt` | Prepared/submitted automation attempts and results. |

## Important Views

| View | Obsidian use |
|---|---|
| `v_latest_benefit_status` | Base table-like view for latest per-benefit status. |
| `v_action_items` | Action-first list of unused, partial, or nearly used-up credits. |
| `v_benefit_type_matrix` | Cross-card comparison grouped by benefit type. |
| `v_latest_spend_trackers` | Spend thresholds such as free-night or flight-credit unlocks. |
| `v_current_credit_utilization_chart` | Chart source for used vs remaining credits. |
| `v_capture_coverage` | Audit coverage by card. |
| `v_wallet_summary` | Lifecycle counts by owner and issuer. |
| `v_live_cards` | Current wallet surface. |
| `v_reconciliation_queue` | Seed-vs-observation issues to review. |
| `v_benefit_automation_candidates` | Supervised candidates for reminders or playbooks. |
| `v_automation_opportunity_summary` | Chart-friendly opportunity counts. |

## Status Codes

| Status | Meaning |
|---|---|
| `used_up` | Current period complete. |
| `almost_used_up` | Small remaining amount. |
| `partial` | Some credit used, meaningful amount remains. |
| `unused` | No credit used in current period. |
| `not_triggered` | Spend threshold or qualifying action not yet triggered. |
| `unknown` | Official benefit exists, tracker not captured. |
| `portal_blocker` | Portal prevented capture. |
| `not_applicable` | Benefit does not apply for the period/card. |

## Design Notes

- Store money as integer cents.
- Store captured state as snapshots, never destructive overwrites.
- Store official benefits separately from portal observations.
- Store source observations separately from reconciled card truth.
- Generate automation opportunities, but keep actual redemption attempts explicitly auditable.
- Obsidian should query views, not reproduce joins in notes.
- Public repo files must stay generic. Real DB files remain local-only.
