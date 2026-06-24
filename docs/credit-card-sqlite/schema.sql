PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS account_owner (
  owner_id TEXT PRIMARY KEY,
  display_label TEXT NOT NULL,
  notes TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS issuer (
  issuer_id TEXT PRIMARY KEY,
  issuer_name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS card_product (
  product_id TEXT PRIMARY KEY,
  issuer_id TEXT NOT NULL REFERENCES issuer(issuer_id),
  product_name TEXT NOT NULL,
  network TEXT,
  card_family TEXT,
  is_business INTEGER NOT NULL DEFAULT 0 CHECK (is_business IN (0, 1)),
  is_charge_card INTEGER NOT NULL DEFAULT 0 CHECK (is_charge_card IN (0, 1)),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (issuer_id, product_name)
);

CREATE TABLE IF NOT EXISTS card_instance (
  card_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES account_owner(owner_id),
  product_id TEXT NOT NULL REFERENCES card_product(product_id),
  display_label TEXT NOT NULL,
  last_digits TEXT,
  card_state TEXT NOT NULL DEFAULT 'live'
    CHECK (card_state IN ('live', 'closed', 'product_changed', 'unknown')),
  opened_at TEXT,
  closed_at TEXT,
  next_anniversary_at TEXT,
  source_system TEXT,
  source_key TEXT,
  external_user_id TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS card_lifecycle_event (
  event_id TEXT PRIMARY KEY,
  card_id TEXT NOT NULL REFERENCES card_instance(card_id),
  event_type TEXT NOT NULL
    CHECK (event_type IN ('opened', 'closed', 'product_changed', 'observed_live', 'observed_missing', 'manual_correction')),
  event_at TEXT,
  source_system TEXT NOT NULL,
  source_key TEXT,
  event_note TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS card_source_record (
  source_record_id TEXT PRIMARY KEY,
  run_id TEXT REFERENCES capture_run(run_id),
  source_system TEXT NOT NULL,
  source_key TEXT NOT NULL,
  owner_hint TEXT,
  issuer_guess TEXT,
  product_guess TEXT,
  display_name TEXT NOT NULL,
  last_digits TEXT,
  observed_state TEXT NOT NULL DEFAULT 'unknown'
    CHECK (observed_state IN ('live', 'closed', 'deleted', 'unknown')),
  opened_at TEXT,
  closed_at TEXT,
  next_anniversary_at TEXT,
  raw_json TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (source_system, source_key)
);

CREATE TABLE IF NOT EXISTS card_reconciliation_issue (
  issue_id TEXT PRIMARY KEY,
  run_id TEXT REFERENCES capture_run(run_id),
  card_id TEXT REFERENCES card_instance(card_id),
  source_record_id TEXT REFERENCES card_source_record(source_record_id),
  issue_type TEXT NOT NULL,
  issue_state TEXT NOT NULL DEFAULT 'open'
    CHECK (issue_state IN ('open', 'applied', 'ignored', 'needs_review')),
  severity TEXT NOT NULL DEFAULT 'info'
    CHECK (severity IN ('info', 'warning', 'critical')),
  message TEXT NOT NULL,
  suggested_action TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS benefit_category (
  category_id TEXT PRIMARY KEY,
  category_name TEXT NOT NULL UNIQUE,
  sort_order INTEGER NOT NULL DEFAULT 100
);

CREATE TABLE IF NOT EXISTS benefit_definition (
  benefit_id TEXT PRIMARY KEY,
  category_id TEXT NOT NULL REFERENCES benefit_category(category_id),
  benefit_name TEXT NOT NULL,
  benefit_kind TEXT NOT NULL,
  cadence TEXT NOT NULL
    CHECK (cadence IN ('monthly', 'quarterly', 'semiannual', 'annual', 'multi_year', 'cardmember_year', 'ongoing', 'per_stay', 'spend_threshold', 'unknown')),
  default_currency TEXT NOT NULL DEFAULT 'USD',
  official_amount_cents INTEGER,
  official_threshold_cents INTEGER,
  enrollment_required INTEGER NOT NULL DEFAULT 0 CHECK (enrollment_required IN (0, 1)),
  tracker_expected INTEGER NOT NULL DEFAULT 1 CHECK (tracker_expected IN (0, 1)),
  official_source_url TEXT,
  notes TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS card_benefit (
  card_benefit_id TEXT PRIMARY KEY,
  card_id TEXT NOT NULL REFERENCES card_instance(card_id),
  benefit_id TEXT NOT NULL REFERENCES benefit_definition(benefit_id),
  benefit_state TEXT NOT NULL DEFAULT 'active'
    CHECK (benefit_state IN ('active', 'inactive', 'needs_enrollment', 'unknown')),
  effective_start TEXT,
  effective_end TEXT,
  notes TEXT,
  UNIQUE (card_id, benefit_id, effective_start)
);

CREATE TABLE IF NOT EXISTS capture_run (
  run_id TEXT PRIMARY KEY,
  captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  source_system TEXT NOT NULL,
  source_mode TEXT NOT NULL
    CHECK (source_mode IN ('portal', 'official_public_page', 'manual_note', 'import_script')),
  operator TEXT,
  scope_note TEXT,
  raw_artifact_path TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS benefit_status_snapshot (
  snapshot_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES capture_run(run_id),
  card_benefit_id TEXT NOT NULL REFERENCES card_benefit(card_benefit_id),
  period_type TEXT NOT NULL
    CHECK (period_type IN ('monthly', 'quarterly', 'semiannual', 'annual', 'multi_year', 'cardmember_year', 'ongoing', 'unknown')),
  period_label TEXT NOT NULL,
  period_start TEXT,
  period_end TEXT,
  is_current_period INTEGER NOT NULL DEFAULT 1 CHECK (is_current_period IN (0, 1)),
  status_code TEXT NOT NULL
    CHECK (status_code IN ('used_up', 'almost_used_up', 'partial', 'unused', 'not_triggered', 'unknown', 'portal_blocker', 'not_applicable')),
  used_amount_cents INTEGER,
  limit_amount_cents INTEGER,
  remaining_amount_cents INTEGER,
  currency TEXT NOT NULL DEFAULT 'USD',
  tracker_text TEXT,
  confidence TEXT NOT NULL DEFAULT 'portal'
    CHECK (confidence IN ('portal', 'official_expected_only', 'manual_estimate', 'unknown')),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS spend_tracker_snapshot (
  tracker_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES capture_run(run_id),
  card_benefit_id TEXT NOT NULL REFERENCES card_benefit(card_benefit_id),
  tracker_name TEXT NOT NULL,
  period_label TEXT NOT NULL,
  spent_cents INTEGER NOT NULL DEFAULT 0,
  threshold_cents INTEGER NOT NULL,
  remaining_cents INTEGER GENERATED ALWAYS AS (
    CASE
      WHEN threshold_cents - spent_cents > 0 THEN threshold_cents - spent_cents
      ELSE 0
    END
  ) VIRTUAL,
  reward_description TEXT,
  tracker_text TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS benefit_note (
  note_id TEXT PRIMARY KEY,
  run_id TEXT REFERENCES capture_run(run_id),
  card_benefit_id TEXT REFERENCES card_benefit(card_benefit_id),
  note_type TEXT NOT NULL
    CHECK (note_type IN ('portal_text', 'manual_note', 'migration_note', 'review_note', 'blocker')),
  note_text TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS benefit_automation_rule (
  rule_id TEXT PRIMARY KEY,
  benefit_id TEXT REFERENCES benefit_definition(benefit_id),
  category_id TEXT REFERENCES benefit_category(category_id),
  rule_name TEXT NOT NULL,
  automation_kind TEXT NOT NULL
    CHECK (automation_kind IN ('reminder', 'purchase_reimbursement', 'booking_change', 'enrollment_check', 'manual_playbook', 'other')),
  automation_state TEXT NOT NULL DEFAULT 'manual_review'
    CHECK (automation_state IN ('enabled', 'manual_review', 'disabled')),
  safety_level TEXT NOT NULL DEFAULT 'requires_confirmation'
    CHECK (safety_level IN ('informational', 'requires_confirmation', 'high_risk')),
  requires_user_confirmation INTEGER NOT NULL DEFAULT 1 CHECK (requires_user_confirmation IN (0, 1)),
  trigger_summary TEXT,
  playbook_note_path TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS benefit_action_opportunity (
  opportunity_id TEXT PRIMARY KEY,
  run_id TEXT REFERENCES capture_run(run_id),
  card_benefit_id TEXT NOT NULL REFERENCES card_benefit(card_benefit_id),
  rule_id TEXT REFERENCES benefit_automation_rule(rule_id),
  opportunity_type TEXT NOT NULL,
  priority TEXT NOT NULL DEFAULT 'medium'
    CHECK (priority IN ('high', 'medium', 'low', 'cleanup')),
  opportunity_state TEXT NOT NULL DEFAULT 'open'
    CHECK (opportunity_state IN ('open', 'snoozed', 'approved', 'attempted', 'completed', 'blocked', 'dismissed')),
  estimated_value_cents INTEGER,
  deadline_at TEXT,
  action_summary TEXT NOT NULL,
  requires_user_confirmation INTEGER NOT NULL DEFAULT 1 CHECK (requires_user_confirmation IN (0, 1)),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS benefit_redemption_attempt (
  attempt_id TEXT PRIMARY KEY,
  opportunity_id TEXT NOT NULL REFERENCES benefit_action_opportunity(opportunity_id),
  attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  executor TEXT NOT NULL,
  action_state TEXT NOT NULL
    CHECK (action_state IN ('prepared', 'user_confirmed', 'submitted', 'succeeded', 'failed', 'blocked', 'cancelled')),
  result_summary TEXT,
  artifact_path TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_card_instance_owner ON card_instance(owner_id);
CREATE INDEX IF NOT EXISTS idx_card_instance_state ON card_instance(card_state);
CREATE INDEX IF NOT EXISTS idx_card_benefit_card ON card_benefit(card_id);
CREATE INDEX IF NOT EXISTS idx_lifecycle_card ON card_lifecycle_event(card_id);
CREATE INDEX IF NOT EXISTS idx_source_record_system_key ON card_source_record(source_system, source_key);
CREATE INDEX IF NOT EXISTS idx_reconciliation_state ON card_reconciliation_issue(issue_state, severity);
CREATE INDEX IF NOT EXISTS idx_status_card_benefit_period ON benefit_status_snapshot(card_benefit_id, period_label, created_at);
CREATE INDEX IF NOT EXISTS idx_status_run ON benefit_status_snapshot(run_id);
CREATE INDEX IF NOT EXISTS idx_spend_run ON spend_tracker_snapshot(run_id);
CREATE INDEX IF NOT EXISTS idx_opportunity_state ON benefit_action_opportunity(opportunity_state, priority);
CREATE INDEX IF NOT EXISTS idx_attempt_opportunity ON benefit_redemption_attempt(opportunity_id);

CREATE VIEW IF NOT EXISTS v_wallet_summary AS
SELECT
  o.display_label AS owner_label,
  i.issuer_name,
  COUNT(*) AS total_cards,
  SUM(CASE WHEN ci.card_state = 'live' THEN 1 ELSE 0 END) AS live_cards,
  SUM(CASE WHEN ci.card_state = 'closed' THEN 1 ELSE 0 END) AS closed_cards,
  SUM(CASE WHEN ci.card_state = 'product_changed' THEN 1 ELSE 0 END) AS product_changed_cards
FROM card_instance ci
JOIN account_owner o ON o.owner_id = ci.owner_id
JOIN card_product cp ON cp.product_id = ci.product_id
JOIN issuer i ON i.issuer_id = cp.issuer_id
GROUP BY o.display_label, i.issuer_name
ORDER BY o.display_label, i.issuer_name;

CREATE VIEW IF NOT EXISTS v_live_cards AS
SELECT
  o.display_label AS owner_label,
  i.issuer_name,
  cp.product_name,
  ci.display_label AS card_label,
  ci.last_digits,
  ci.opened_at,
  ci.next_anniversary_at,
  ci.source_system,
  ci.source_key
FROM card_instance ci
JOIN account_owner o ON o.owner_id = ci.owner_id
JOIN card_product cp ON cp.product_id = ci.product_id
JOIN issuer i ON i.issuer_id = cp.issuer_id
WHERE ci.card_state = 'live'
ORDER BY o.display_label, i.issuer_name, cp.product_name, ci.opened_at;

CREATE VIEW IF NOT EXISTS v_closed_cards AS
SELECT
  o.display_label AS owner_label,
  i.issuer_name,
  cp.product_name,
  ci.display_label AS card_label,
  ci.opened_at,
  ci.closed_at,
  ci.source_system
FROM card_instance ci
JOIN account_owner o ON o.owner_id = ci.owner_id
JOIN card_product cp ON cp.product_id = ci.product_id
JOIN issuer i ON i.issuer_id = cp.issuer_id
WHERE ci.card_state = 'closed'
ORDER BY ci.closed_at DESC, o.display_label, cp.product_name;

CREATE VIEW IF NOT EXISTS v_reconciliation_queue AS
SELECT
  r.issue_state,
  r.severity,
  r.issue_type,
  o.display_label AS owner_label,
  ci.display_label AS card_label,
  sr.display_name AS source_display_name,
  r.message,
  r.suggested_action,
  r.created_at
FROM card_reconciliation_issue r
LEFT JOIN card_instance ci ON ci.card_id = r.card_id
LEFT JOIN account_owner o ON o.owner_id = ci.owner_id
LEFT JOIN card_source_record sr ON sr.source_record_id = r.source_record_id
ORDER BY
  CASE r.issue_state WHEN 'open' THEN 1 WHEN 'needs_review' THEN 2 WHEN 'applied' THEN 3 ELSE 9 END,
  CASE r.severity WHEN 'critical' THEN 1 WHEN 'warning' THEN 2 ELSE 3 END,
  r.created_at DESC;

CREATE VIEW IF NOT EXISTS v_benefit_automation_candidates AS
SELECT
  CASE
    WHEN benefit_kind = 'spend_tracker' OR lower(period_label) LIKE '%spend%' THEN 'low'
    WHEN status_code IN ('unused', 'not_triggered') THEN 'high'
    WHEN status_code = 'almost_used_up' THEN 'cleanup'
    WHEN status_code = 'partial' THEN 'medium'
    ELSE 'low'
  END AS priority,
  owner_label,
  card_label,
  category_name,
  benefit_name,
  period_label,
  status_code,
  used_display,
  remaining_display,
  remaining_amount_cents,
  confidence,
  captured_at,
  'Review or create a supervised playbook for this unused/remaining benefit.' AS suggested_next_step
FROM v_latest_benefit_status
WHERE status_code IN ('unused', 'not_triggered', 'almost_used_up', 'partial')
  AND (remaining_amount_cents IS NULL OR remaining_amount_cents > 0)
ORDER BY
  CASE
    WHEN benefit_kind = 'spend_tracker' OR lower(period_label) LIKE '%spend%' THEN 4
    WHEN status_code IN ('unused', 'not_triggered') THEN 1
    WHEN status_code = 'almost_used_up' THEN 2
    WHEN status_code = 'partial' THEN 3
    ELSE 9
  END,
  remaining_amount_cents DESC,
  category_name,
  benefit_name;

CREATE VIEW IF NOT EXISTS v_automation_opportunity_summary AS
SELECT
  priority,
  opportunity_type,
  opportunity_state,
  COUNT(*) AS opportunity_count,
  printf('$%.2f', COALESCE(SUM(estimated_value_cents), 0) / 100.0) AS estimated_value_display
FROM benefit_action_opportunity
GROUP BY priority, opportunity_type, opportunity_state
ORDER BY
  CASE priority WHEN 'high' THEN 1 WHEN 'cleanup' THEN 2 WHEN 'medium' THEN 3 WHEN 'low' THEN 4 ELSE 9 END,
  opportunity_type,
  opportunity_state;

CREATE VIEW IF NOT EXISTS v_latest_benefit_status AS
WITH ranked AS (
  SELECT
    s.*,
    row_number() OVER (
      PARTITION BY s.card_benefit_id, s.period_label, s.period_type
      ORDER BY r.captured_at DESC, s.created_at DESC
    ) AS rn
  FROM benefit_status_snapshot s
  JOIN capture_run r ON r.run_id = s.run_id
)
SELECT
  o.display_label AS owner_label,
  ci.card_id,
  cb.card_benefit_id,
  ci.display_label AS card_label,
  cp.product_name,
  bc.category_name,
  bd.benefit_name,
  bd.benefit_kind,
  ranked.period_type,
  ranked.period_label,
  ranked.period_start,
  ranked.period_end,
  ranked.status_code,
  ranked.used_amount_cents,
  ranked.limit_amount_cents,
  ranked.remaining_amount_cents,
  printf('$%.2f', COALESCE(ranked.used_amount_cents, 0) / 100.0) AS used_display,
  printf('$%.2f', COALESCE(ranked.remaining_amount_cents, 0) / 100.0) AS remaining_display,
  ranked.confidence,
  ranked.tracker_text,
  cr.captured_at
FROM ranked
JOIN card_benefit cb ON cb.card_benefit_id = ranked.card_benefit_id
JOIN card_instance ci ON ci.card_id = cb.card_id
JOIN account_owner o ON o.owner_id = ci.owner_id
JOIN card_product cp ON cp.product_id = ci.product_id
JOIN benefit_definition bd ON bd.benefit_id = cb.benefit_id
JOIN benefit_category bc ON bc.category_id = bd.category_id
JOIN capture_run cr ON cr.run_id = ranked.run_id
WHERE ranked.rn = 1;

CREATE VIEW IF NOT EXISTS v_action_items AS
SELECT
  CASE
    WHEN status_code IN ('unused', 'not_triggered') THEN 1
    WHEN status_code = 'almost_used_up' THEN 2
    WHEN status_code = 'partial' THEN 3
    ELSE 9
  END AS priority_rank,
  owner_label,
  card_label,
  category_name,
  benefit_name,
  period_label,
  status_code,
  used_display,
  remaining_display,
  confidence,
  captured_at
FROM v_latest_benefit_status
WHERE status_code IN ('unused', 'not_triggered', 'almost_used_up', 'partial')
  AND (remaining_amount_cents IS NULL OR remaining_amount_cents > 0)
ORDER BY priority_rank, category_name, benefit_name, card_label;

CREATE VIEW IF NOT EXISTS v_benefit_type_matrix AS
SELECT
  category_name,
  benefit_name,
  group_concat(CASE WHEN status_code = 'used_up' THEN card_label END, '; ') AS used_up_cards,
  group_concat(CASE WHEN status_code IN ('partial', 'almost_used_up') THEN card_label || ' (' || used_display || ' used)' END, '; ') AS partial_cards,
  group_concat(CASE WHEN status_code IN ('unused', 'not_triggered') THEN card_label END, '; ') AS unused_cards,
  group_concat(CASE WHEN status_code IN ('unknown', 'portal_blocker') THEN card_label || ' (' || status_code || ')' END, '; ') AS unknown_cards
FROM v_latest_benefit_status
GROUP BY category_name, benefit_name
ORDER BY category_name, benefit_name;

CREATE VIEW IF NOT EXISTS v_latest_spend_trackers AS
WITH ranked AS (
  SELECT
    st.*,
    row_number() OVER (
      PARTITION BY st.card_benefit_id, st.tracker_name, st.period_label
      ORDER BY r.captured_at DESC, st.created_at DESC
    ) AS rn
  FROM spend_tracker_snapshot st
  JOIN capture_run r ON r.run_id = st.run_id
)
SELECT
  o.display_label AS owner_label,
  ci.display_label AS card_label,
  bd.benefit_name,
  ranked.tracker_name,
  ranked.period_label,
  ranked.spent_cents,
  ranked.threshold_cents,
  ranked.remaining_cents,
  printf('$%.2f', ranked.spent_cents / 100.0) AS spent_display,
  printf('$%.2f', ranked.threshold_cents / 100.0) AS threshold_display,
  printf('$%.2f', ranked.remaining_cents / 100.0) AS remaining_display,
  ranked.reward_description,
  cr.captured_at
FROM ranked
JOIN card_benefit cb ON cb.card_benefit_id = ranked.card_benefit_id
JOIN card_instance ci ON ci.card_id = cb.card_id
JOIN account_owner o ON o.owner_id = ci.owner_id
JOIN benefit_definition bd ON bd.benefit_id = cb.benefit_id
JOIN capture_run cr ON cr.run_id = ranked.run_id
WHERE ranked.rn = 1
ORDER BY remaining_cents DESC;

CREATE VIEW IF NOT EXISTS v_current_credit_utilization_chart AS
SELECT
  benefit_name,
  card_label,
  COALESCE(used_amount_cents, 0) / 100.0 AS used_dollars,
  COALESCE(remaining_amount_cents, 0) / 100.0 AS remaining_dollars
FROM v_latest_benefit_status
WHERE limit_amount_cents IS NOT NULL
  AND period_type IN ('monthly', 'quarterly', 'semiannual', 'annual')
  AND status_code NOT IN ('unknown', 'portal_blocker', 'not_applicable');

CREATE VIEW IF NOT EXISTS v_capture_coverage AS
SELECT
  o.display_label AS owner_label,
  ci.display_label AS card_label,
  cp.product_name,
  COUNT(DISTINCT cb.card_benefit_id) AS configured_benefits,
  COUNT(DISTINCT s.card_benefit_id) AS benefits_with_status,
  MAX(cr.captured_at) AS last_captured_at
FROM card_instance ci
JOIN account_owner o ON o.owner_id = ci.owner_id
JOIN card_product cp ON cp.product_id = ci.product_id
LEFT JOIN card_benefit cb ON cb.card_id = ci.card_id
LEFT JOIN benefit_status_snapshot s ON s.card_benefit_id = cb.card_benefit_id
LEFT JOIN capture_run cr ON cr.run_id = s.run_id
WHERE ci.card_state = 'live'
GROUP BY o.display_label, ci.display_label, cp.product_name
ORDER BY o.display_label, ci.display_label;
