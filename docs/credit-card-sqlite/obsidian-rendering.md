# Obsidian Rendering Plan

Last updated: 2026-06-23

## Plugin

Use Obsidian community plugin `SQLite DB` (`sqlite-db`).

The plugin is configured globally with one local database path. Its code blocks do not embed a `source:` path. They query whichever SQLite file is configured in plugin settings.

Recommended settings after review:

```json
{
  "mode": "local",
  "dbFilePath": "<absolute path or symlink path to pointclaw.sqlite>"
}
```

For the initial install, leave `dbFilePath` blank until the reviewed schema is accepted and the database is created.

## Query Blocks

### Wallet Summary

```sql
table: v_wallet_summary
columns: owner_label, issuer_name, total_cards, live_cards, closed_cards, product_changed_cards
orderBy: owner_label
orderDirection: asc
limit: 200
```

### Reconciliation Queue

```sql
table: v_reconciliation_queue
columns: issue_state, severity, issue_type, owner_label, card_label, source_display_name, message, suggested_action
orderBy: issue_state
orderDirection: asc
limit: 200
```

### Quick Action Items

```sql
table: v_action_items
columns: owner_label, card_label, category_name, benefit_name, period_label, status_code, used_display, remaining_display
orderBy: priority_rank
orderDirection: asc
limit: 50
```

### Benefit Type Matrix

```sql
table: v_benefit_type_matrix
columns: category_name, benefit_name, used_up_cards, partial_cards, unused_cards, unknown_cards
orderBy: category_name
orderDirection: asc
limit: 200
```

### Latest Spend Trackers

```sql
table: v_latest_spend_trackers
columns: owner_label, card_label, benefit_name, tracker_name, period_label, spent_display, threshold_display, remaining_display, reward_description
orderBy: remaining_cents
orderDirection: desc
limit: 100
```

### Capture Coverage

```sql
table: v_capture_coverage
columns: owner_label, card_label, product_name, configured_benefits, benefits_with_status, last_captured_at
orderBy: owner_label
orderDirection: asc
limit: 100
```

### Benefit Automation Candidates

```sql
table: v_benefit_automation_candidates
columns: priority, owner_label, card_label, category_name, benefit_name, period_label, status_code, used_display, remaining_display, suggested_next_step
orderBy: priority
orderDirection: asc
limit: 200
```

## Chart Blocks

### Automation Opportunity Summary

```sql-chart
table: v_automation_opportunity_summary
chartType: bar
xColumn: priority
yColumns: opportunity_count
categoryColumn: opportunity_type

chartOptions: {
  stacked: true,
  horizontal: false,
  showLegend: true,
  animations: true,
  tooltips: true
}
```

### Current Credit Utilization

```sql-chart
table: v_current_credit_utilization_chart
chartType: bar
xColumn: benefit_name
yColumns: used_dollars, remaining_dollars
categoryColumn: card_label

chartOptions: {
  stacked: true,
  horizontal: true,
  showLegend: true,
  animations: true,
  tooltips: true
}
```

## Suggested Obsidian Notes

```text
Credit Cards/Benefit Views/Action Items.md
Credit Cards/Benefit Views/By Benefit Type.md
Credit Cards/Benefit Views/Spend Trackers.md
Credit Cards/Benefit Views/Capture Coverage.md
Credit Cards/Benefit Views/Wallet Overview.md
Credit Cards/Benefit Views/Reconciliation Queue.md
Credit Cards/Benefit Views/Benefit Automation Opportunities.md
```

Each note should contain a short explanation plus one live query block. Keep the note prose stable; let SQLite update the data.

## Rendering Limits

- The plugin's `sql` blocks use structured parameters (`table`, `columns`, filters, order, limit).
- Complex joins should live in SQLite views, not in Obsidian notes.
- Obsidian notes should not contain raw personal data or login metadata.
- Use a local-only DB and local-only raw artifacts for portal evidence.
