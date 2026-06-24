#!/usr/bin/env python3
"""Build the local credit-card SQLite database from CSV plus Amex corrections."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

from import_amex_benefit_markdown import (
    benefit_kind,
    cadence,
    category_for,
    parse_benefit_rows,
    parse_coverage,
    parse_money_to_cents,
    parse_used_limit,
    period_type,
    slugify,
    stable_id,
    status_code,
)


DEFAULT_OWNER_PREFIXES = {
    "J": "Owner J",
    "JZ": "Owner J",
    "JB": "Owner J",
    "D": "Owner D",
    "DZ": "Owner D",
}

STANDARD_PRODUCT_NAMES = {
    "amex_platinum": "Platinum Card",
    "amex_business_platinum": "Business Platinum Card",
    "amex_delta_skymiles_gold": "Delta SkyMiles Gold Card",
    "amex_hilton_aspire": "Hilton Honors Aspire Card",
    "amex_hilton_surpass": "Hilton Honors Surpass Card",
    "amex_marriott_bonvoy_brilliant": "Marriott Bonvoy Brilliant Card",
    "amex_corporate_card": "Corporate Card",
}


@dataclass(frozen=True)
class AmexCardObservation:
    owner: str
    card_label: str
    product_name: str
    product_id: str
    last_digits: str | None


def truthy(value: str | None) -> bool:
    return (value or "").strip().upper() in {"TRUE", "YES", "1"}


def split_owner_prefix(display_name: str, owner_prefixes: dict[str, str]) -> tuple[str, str]:
    match = re.match(r"^([A-Za-z]{1,2})\s*-\s*(.+)$", display_name.strip())
    if not match:
        return "Unassigned CSV Owner", display_name.strip()
    prefix, rest = match.group(1).upper(), match.group(2)
    owner = owner_prefixes.get(prefix, "Unassigned CSV Owner")
    return owner, rest.strip()


def infer_issuer(product_name: str, product_id: str) -> tuple[str, str]:
    lower = product_name.lower()
    if product_id.startswith("amex_") or "amex" in lower or "american express" in lower:
        return "american_express", "American Express"
    if lower.startswith("boa ") or "bank of america" in lower or lower.startswith("boa"):
        return "bank_of_america", "Bank of America"
    if lower.startswith("chase "):
        return "chase", "Chase"
    if lower.startswith("citi") or lower.startswith("citibusiness"):
        return "citi", "Citi"
    if lower.startswith("us bank"):
        return "us_bank", "US Bank"
    if lower.startswith("wells fargo"):
        return "wells_fargo", "Wells Fargo"
    if lower.startswith("discover"):
        return "discover", "Discover"
    if lower.startswith("barclay") or lower.startswith("barclays"):
        return "barclays", "Barclays"
    if lower.startswith("capital one"):
        return "capital_one", "Capital One"
    if lower.startswith("bilt"):
        return "bilt", "Bilt"
    if lower.startswith("coinbase"):
        return "coinbase", "Coinbase"
    return slugify(product_name.split(" ", 1)[0]), product_name.split(" ", 1)[0]


def normalize_product_id(product_name: str) -> str:
    normalized = slugify(product_name)
    aliases = {
        "amex_platinum": "amex_platinum",
        "platinum_card": "amex_platinum",
        "american_express_platinum": "amex_platinum",
        "amex_business_platinum": "amex_business_platinum",
        "business_platinum_card": "amex_business_platinum",
        "amex_delta_skymiles_gold": "amex_delta_skymiles_gold",
        "delta_skymiles_gold_card": "amex_delta_skymiles_gold",
        "amex_hilton_aspire": "amex_hilton_aspire",
        "amex_hilton_honors_aspire": "amex_hilton_aspire",
        "hilton_honors_aspire_card": "amex_hilton_aspire",
        "amex_hilton_surpass": "amex_hilton_surpass",
        "hilton_honors_surpass_card": "amex_hilton_surpass",
        "amex_spg_luxury": "amex_marriott_bonvoy_brilliant",
        "marriott_bonvoy_brilliant_card": "amex_marriott_bonvoy_brilliant",
        "corporate_card": "amex_corporate_card",
        "amex_corporate_card": "amex_corporate_card",
    }
    return aliases.get(normalized, normalized)


def product_name_for(product_name: str, product_id: str) -> str:
    return STANDARD_PRODUCT_NAMES.get(product_id, product_name)


def upsert_owner(cur: sqlite3.Cursor, owner_label: str, notes: str) -> str:
    owner_id = slugify(owner_label)
    cur.execute(
        "INSERT OR IGNORE INTO account_owner(owner_id, display_label, notes) VALUES (?, ?, ?)",
        (owner_id, owner_label, notes),
    )
    return owner_id


def upsert_product(cur: sqlite3.Cursor, product_name: str, product_id: str) -> str:
    issuer_id, issuer_name = infer_issuer(product_name, product_id)
    cur.execute("INSERT OR IGNORE INTO issuer(issuer_id, issuer_name) VALUES (?, ?)", (issuer_id, issuer_name))
    is_business = 1 if any(term in product_name.lower() for term in ["business", "corporate"]) else 0
    is_charge = 1 if any(term in product_name.lower() for term in ["platinum", "gold", "corporate"]) else 0
    cur.execute(
        """
        INSERT OR REPLACE INTO card_product(
          product_id, issuer_id, product_name, network, card_family, is_business, is_charge_card
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (product_id, issuer_id, product_name_for(product_name, product_id), issuer_name, product_name, is_business, is_charge),
    )
    return product_id


def insert_capture_run(
    cur: sqlite3.Cursor,
    run_id: str,
    captured_at: str,
    source_system: str,
    source_mode: str,
    raw_artifact_path: str,
    scope_note: str,
) -> None:
    cur.execute(
        """
        INSERT OR REPLACE INTO capture_run(
          run_id, captured_at, source_system, source_mode, operator, scope_note, raw_artifact_path
        ) VALUES (?, ?, ?, ?, 'codex_importer', ?, ?)
        """,
        (run_id, captured_at, source_system, source_mode, scope_note, raw_artifact_path),
    )


def insert_lifecycle(
    cur: sqlite3.Cursor,
    card_id: str,
    event_type: str,
    event_at: str | None,
    source_system: str,
    source_key: str,
    note: str,
) -> None:
    cur.execute(
        """
        INSERT OR REPLACE INTO card_lifecycle_event(
          event_id, card_id, event_type, event_at, source_system, source_key, event_note
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (stable_id("evt", card_id, event_type, event_at or "", source_key), card_id, event_type, event_at, source_system, source_key, note),
    )


def insert_source_record(
    cur: sqlite3.Cursor,
    run_id: str,
    source_system: str,
    source_key: str,
    owner_hint: str,
    issuer_guess: str,
    product_guess: str,
    display_name: str,
    observed_state: str,
    raw_json: dict[str, str],
    last_digits: str | None = None,
    opened_at: str | None = None,
    closed_at: str | None = None,
    next_anniversary_at: str | None = None,
) -> str:
    source_record_id = stable_id("src", source_system, source_key)
    cur.execute(
        """
        INSERT OR REPLACE INTO card_source_record(
          source_record_id, run_id, source_system, source_key, owner_hint, issuer_guess,
          product_guess, display_name, last_digits, observed_state, opened_at, closed_at,
          next_anniversary_at, raw_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            source_record_id,
            run_id,
            source_system,
            source_key,
            owner_hint,
            issuer_guess,
            product_guess,
            display_name,
            last_digits,
            observed_state,
            opened_at,
            closed_at,
            next_anniversary_at,
            json.dumps(raw_json, ensure_ascii=False, sort_keys=True),
        ),
    )
    return source_record_id


def add_issue(
    cur: sqlite3.Cursor,
    run_id: str,
    issue_type: str,
    issue_state: str,
    severity: str,
    message: str,
    suggested_action: str | None,
    card_id: str | None = None,
    source_record_id: str | None = None,
) -> None:
    issue_id = stable_id("issue", run_id, issue_type, card_id or "", source_record_id or "", message)
    cur.execute(
        """
        INSERT OR REPLACE INTO card_reconciliation_issue(
          issue_id, run_id, card_id, source_record_id, issue_type, issue_state, severity,
          message, suggested_action, resolved_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CASE WHEN ? = 'applied' THEN CURRENT_TIMESTAMP ELSE NULL END)
        """,
        (issue_id, run_id, card_id, source_record_id, issue_type, issue_state, severity, message, suggested_action, issue_state),
    )


def import_csv_seed(conn: sqlite3.Connection, csv_path: Path, captured_at: str, owner_prefixes: dict[str, str]) -> dict[str, int]:
    cur = conn.cursor()
    run_id = stable_id("run", "csv", str(csv_path), captured_at)
    insert_capture_run(
        cur,
        run_id,
        captured_at,
        "credit-card csv export",
        "import_script",
        str(csv_path),
        "Initial card-instance seed from exported credit-card CSV.",
    )

    inserted_cards = 0
    skipped_deleted = 0
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        for line_no, row in enumerate(csv.DictReader(f), start=2):
            owner_label, clean_name = split_owner_prefix(row["displayName"], owner_prefixes)
            product_id = normalize_product_id(clean_name)
            product_name = product_name_for(clean_name, product_id)
            issuer_id, issuer_name = infer_issuer(product_name, product_id)
            observed_state = "deleted" if truthy(row.get("is_deleted")) else "closed" if truthy(row.get("isClosed")) else "live"
            source_key = stable_id("csvrow", row.get("user_id", ""), row.get("displayName", ""), row.get("approvedDate", ""), row.get("created_at", ""), str(line_no))
            source_record_id = insert_source_record(
                cur,
                run_id,
                "csv_export",
                source_key,
                owner_label,
                issuer_name,
                product_name,
                row["displayName"],
                observed_state,
                row,
                opened_at=row.get("approvedDate") or None,
                closed_at=row.get("closedDate") or None,
                next_anniversary_at=row.get("nextAnniversaryDate") or None,
            )
            if observed_state == "deleted":
                skipped_deleted += 1
                add_issue(
                    cur,
                    run_id,
                    "csv_deleted_row_skipped",
                    "ignored",
                    "info",
                    f"Skipped deleted CSV row: {row['displayName']}",
                    "No card_instance inserted for deleted source row.",
                    source_record_id=source_record_id,
                )
                continue

            owner_id = upsert_owner(cur, owner_label, "Imported from CSV export; Amex portal can correct owner/card-tail details.")
            upsert_product(cur, product_name, product_id)
            card_id = stable_id("card", "csv", source_key)
            card_state = "closed" if observed_state == "closed" else "live"
            cur.execute(
                """
                INSERT OR REPLACE INTO card_instance(
                  card_id, owner_id, product_id, display_label, last_digits, card_state, opened_at,
                  closed_at, next_anniversary_at, source_system, source_key, external_user_id
                ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, 'csv_export', ?, ?)
                """,
                (
                    card_id,
                    owner_id,
                    product_id,
                    row["displayName"],
                    card_state,
                    row.get("approvedDate") or None,
                    row.get("closedDate") or None,
                    row.get("nextAnniversaryDate") or None,
                    source_key,
                    row.get("user_id") or None,
                ),
            )
            insert_lifecycle(cur, card_id, "opened", row.get("approvedDate") or None, "csv_export", source_key, "CSV approvedDate.")
            if truthy(row.get("isClosed")):
                insert_lifecycle(cur, card_id, "closed", row.get("closedDate") or None, "csv_export", source_key, "CSV isClosed=true.")
            if truthy(row.get("isProductChange")):
                insert_lifecycle(cur, card_id, "product_changed", row.get("update_at") or None, "csv_export", source_key, "CSV isProductChange=true.")
            inserted_cards += 1

    conn.commit()
    return {"csv_cards": inserted_cards, "csv_deleted_rows": skipped_deleted}


def extract_amex_cards(markdown: str) -> list[AmexCardObservation]:
    seen: dict[tuple[str, str], AmexCardObservation] = {}
    for row in parse_benefit_rows(markdown):
        product_id = normalize_product_id(row.product_name)
        seen[(row.owner, row.card_label)] = AmexCardObservation(
            owner=row.owner,
            card_label=row.card_label,
            product_name=product_name_for(row.product_name, product_id),
            product_id=product_id,
            last_digits=row.last_digits,
        )
    return list(seen.values())


def choose_csv_candidate(
    candidates: list[sqlite3.Row],
    observation: AmexCardObservation,
    used_card_ids: set[str],
) -> sqlite3.Row | None:
    owner_id = slugify(observation.owner)
    usable = [c for c in candidates if c["product_id"] == observation.product_id and c["card_id"] not in used_card_ids]
    if not usable:
        return None
    exact_owner = [c for c in usable if c["owner_id"] == owner_id]
    if exact_owner:
        return sorted(exact_owner, key=lambda c: c["opened_at"] or "")[-1]
    unassigned = [c for c in usable if c["owner_id"] == "unassigned_csv_owner"]
    if unassigned:
        return sorted(unassigned, key=lambda c: c["opened_at"] or "")[-1]
    return sorted(usable, key=lambda c: c["opened_at"] or "")[-1]


def apply_amex_corrections(conn: sqlite3.Connection, source_note: Path, captured_at: str) -> tuple[dict[tuple[str, str], str], dict[str, int]]:
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    markdown = source_note.read_text(encoding="utf-8")
    observations = extract_amex_cards(markdown)
    run_id = stable_id("run", "amex-correction", str(source_note), captured_at)
    insert_capture_run(
        cur,
        run_id,
        captured_at,
        "American Express portal correction",
        "manual_note",
        str(source_note),
        "Amex portal card observations amend the CSV seed and provide card tails/owners.",
    )

    for observation in observations:
        upsert_product(cur, observation.product_name, observation.product_id)

    candidates = list(
        cur.execute(
            """
            SELECT ci.*
            FROM card_instance ci
            JOIN card_product cp ON cp.product_id = ci.product_id
            WHERE ci.card_state = 'live'
              AND cp.issuer_id = 'american_express'
            """
        )
    )
    used_card_ids: set[str] = set()
    card_id_by_observation: dict[tuple[str, str], str] = {}
    matched = 0
    created = 0

    for observation in sorted(observations, key=lambda obs: (obs.owner, obs.product_id, obs.card_label)):
        source_key = stable_id("amexcard", observation.owner, observation.card_label, observation.last_digits or "")
        source_record_id = insert_source_record(
            cur,
            run_id,
            "amex_portal",
            source_key,
            observation.owner,
            "American Express",
            observation.product_name,
            observation.card_label,
            "live",
            {
                "owner": observation.owner,
                "card_label": observation.card_label,
                "product_name": observation.product_name,
                "last_digits": observation.last_digits or "",
            },
            last_digits=observation.last_digits,
        )
        owner_id = upsert_owner(cur, observation.owner, "Observed in Amex portal correction.")
        candidate = choose_csv_candidate(candidates, observation, used_card_ids)
        if candidate:
            card_id = candidate["card_id"]
            used_card_ids.add(card_id)
            cur.execute(
                """
                UPDATE card_instance
                SET owner_id = ?, product_id = ?, display_label = ?, last_digits = ?,
                    card_state = 'live', source_system = 'csv_export+amex_portal',
                    updated_at = CURRENT_TIMESTAMP
                WHERE card_id = ?
                """,
                (owner_id, observation.product_id, observation.card_label, observation.last_digits, card_id),
            )
            insert_lifecycle(cur, card_id, "observed_live", captured_at, "amex_portal", source_key, "Amex portal observed card as live.")
            add_issue(
                cur,
                run_id,
                "amex_correction_applied",
                "applied",
                "info",
                f"Matched Amex portal card {observation.card_label} to CSV seed card {candidate['display_label']}.",
                "No action needed unless the match looks wrong.",
                card_id=card_id,
                source_record_id=source_record_id,
            )
            matched += 1
        else:
            card_id = stable_id("card", "amex", observation.owner, observation.product_name, observation.last_digits or observation.card_label)
            cur.execute(
                """
                INSERT OR REPLACE INTO card_instance(
                  card_id, owner_id, product_id, display_label, last_digits, card_state,
                  source_system, source_key
                ) VALUES (?, ?, ?, ?, ?, 'live', 'amex_portal', ?)
                """,
                (card_id, owner_id, observation.product_id, observation.card_label, observation.last_digits, source_key),
            )
            insert_lifecycle(cur, card_id, "observed_live", captured_at, "amex_portal", source_key, "Amex portal observed card as live; no CSV seed match.")
            add_issue(
                cur,
                run_id,
                "amex_live_card_missing_from_csv",
                "needs_review",
                "warning",
                f"Amex portal card {observation.card_label} did not have a clear CSV seed match.",
                "Review whether this is a newly opened card, missing CSV row, or product-name mismatch.",
                card_id=card_id,
                source_record_id=source_record_id,
            )
            created += 1
        card_id_by_observation[(observation.owner, observation.card_label)] = card_id

    amex_csv_unmatched = list(
        cur.execute(
            """
            SELECT ci.card_id, ci.display_label
            FROM card_instance ci
            JOIN card_product cp ON cp.product_id = ci.product_id
            WHERE ci.card_state = 'live'
              AND cp.issuer_id = 'american_express'
              AND ci.source_system = 'csv_export'
            """
        )
    )
    for row in amex_csv_unmatched:
        add_issue(
            cur,
            run_id,
            "csv_live_amex_not_seen_in_portal",
            "needs_review",
            "warning",
            f"CSV marks live Amex card {row['display_label']}, but the Amex correction note did not observe it.",
            "Review whether it is held under another login, closed, product-changed, or a CSV duplicate.",
            card_id=row["card_id"],
        )

    conn.commit()
    return card_id_by_observation, {
        "amex_observed_cards": len(observations),
        "amex_matched_csv_cards": matched,
        "amex_created_cards": created,
        "amex_unmatched_csv_live_cards": len(amex_csv_unmatched),
    }


def import_amex_benefits(
    conn: sqlite3.Connection,
    source_note: Path,
    captured_at: str,
    card_id_by_observation: dict[tuple[str, str], str],
) -> dict[str, int]:
    cur = conn.cursor()
    markdown = source_note.read_text(encoding="utf-8")
    rows = parse_benefit_rows(markdown)
    coverage = parse_coverage(markdown)
    run_id = stable_id("run", "amex-benefits", str(source_note), captured_at)
    insert_capture_run(
        cur,
        run_id,
        captured_at,
        "American Express benefits audit",
        "manual_note",
        str(source_note),
        "Migration of Amex portal benefit/status audit into SQLite source of truth.",
    )

    categories = sorted({category_for(r.benefit_name, r.product_name, r.period_label) for r in rows})
    for order, category in enumerate(categories, start=1):
        cur.execute(
            "INSERT OR REPLACE INTO benefit_category(category_id, category_name, sort_order) VALUES (?, ?, ?)",
            (slugify(category), category, order * 10),
        )

    seen_benefits: set[str] = set()
    seen_card_benefits: set[str] = set()
    benefit_status_count = 0
    spend_tracker_count = 0
    for row in rows:
        card_id = card_id_by_observation[(row.owner, row.card_label)]
        product_id = normalize_product_id(row.product_name)
        upsert_product(cur, product_name_for(row.product_name, product_id), product_id)

        tracker_status = coverage.get((row.owner, row.card_label))
        if tracker_status:
            cur.execute(
                """
                INSERT OR REPLACE INTO benefit_note(note_id, run_id, card_benefit_id, note_type, note_text)
                VALUES (?, ?, NULL, 'migration_note', ?)
                """,
                (stable_id("note", run_id, card_id, "coverage"), run_id, f"Coverage snapshot status: {tracker_status}"),
            )

        category = category_for(row.benefit_name, row.product_name, row.period_label)
        benefit_id = slugify(row.benefit_name)
        row_cadence = cadence(row.period_label)
        definition_cadence = row_cadence if row_cadence in {"monthly", "quarterly", "semiannual", "annual", "multi_year", "cardmember_year", "ongoing", "per_stay"} else "unknown"
        if benefit_id not in seen_benefits:
            cur.execute(
                """
                INSERT OR REPLACE INTO benefit_definition(
                  benefit_id, category_id, benefit_name, benefit_kind, cadence, notes
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    benefit_id,
                    slugify(category),
                    row.benefit_name,
                    benefit_kind(row.benefit_name, row.period_label, row.notes, row.status_symbol),
                    definition_cadence,
                    "Canonical benefit imported from local Obsidian audit note.",
                ),
            )
            seen_benefits.add(benefit_id)

        card_benefit_id = stable_id("cb", card_id, benefit_id)
        if card_benefit_id not in seen_card_benefits:
            cur.execute(
                """
                INSERT OR REPLACE INTO card_benefit(card_benefit_id, card_id, benefit_id, benefit_state)
                VALUES (?, ?, ?, 'active')
                """,
                (card_benefit_id, card_id, benefit_id),
            )
            seen_card_benefits.add(card_benefit_id)

        used_cents, limit_cents = parse_used_limit(row.used_text)
        remaining_cents = parse_money_to_cents(row.remaining_text)
        if remaining_cents is None and used_cents is not None and limit_cents is not None:
            remaining_cents = max(limit_cents - used_cents, 0)
        code = status_code(row.status_symbol, row.period_label, row.notes)
        row_period_type = period_type(row.period_label)
        snapshot_id = stable_id("snap", run_id, card_benefit_id, row.period_label, row.used_text, row.remaining_text, row.notes)
        tracker_text = " | ".join(
            part
            for part in [
                f"Used: {row.used_text}" if row.used_text else "",
                f"Remaining: {row.remaining_text}" if row.remaining_text else "",
                row.notes,
            ]
            if part
        )
        cur.execute(
            """
            INSERT OR REPLACE INTO benefit_status_snapshot(
              snapshot_id, run_id, card_benefit_id, period_type, period_label,
              status_code, used_amount_cents, limit_amount_cents, remaining_amount_cents,
              tracker_text, confidence
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot_id,
                run_id,
                card_benefit_id,
                row_period_type,
                row.period_label,
                code,
                used_cents,
                limit_cents,
                remaining_cents,
                tracker_text,
                "portal" if code not in {"unknown", "portal_blocker"} else "unknown",
            ),
        )
        benefit_status_count += 1

        lower_text = f"{row.period_label} {row.notes}".lower()
        if used_cents is not None and limit_cents is not None and (
            row.status_symbol == "\U0001f4c8" or "spend" in lower_text or "trigger" in lower_text
        ):
            cur.execute(
                """
                INSERT OR REPLACE INTO spend_tracker_snapshot(
                  tracker_id, run_id, card_benefit_id, tracker_name, period_label,
                  spent_cents, threshold_cents, reward_description, tracker_text
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stable_id("trk", run_id, card_benefit_id, row.period_label, row.used_text),
                    run_id,
                    card_benefit_id,
                    row.benefit_name,
                    row.period_label,
                    used_cents,
                    limit_cents,
                    row.notes,
                    tracker_text,
                ),
            )
            spend_tracker_count += 1

        cur.execute(
            """
            INSERT OR REPLACE INTO benefit_note(note_id, run_id, card_benefit_id, note_type, note_text)
            VALUES (?, ?, ?, 'migration_note', ?)
            """,
            (
                stable_id("note", run_id, card_benefit_id, row.period_label, row.used_text, row.remaining_text, row.notes),
                run_id,
                card_benefit_id,
                tracker_text,
            ),
        )

    conn.commit()
    return {
        "benefit_definitions": len(seen_benefits),
        "card_benefits": len(seen_card_benefits),
        "benefit_status_snapshots": benefit_status_count,
        "spend_trackers": spend_tracker_count,
    }


def seed_action_opportunities(conn: sqlite3.Connection, captured_at: str) -> dict[str, int]:
    cur = conn.cursor()
    run_id = stable_id("run", "benefit-action-opportunities", captured_at)
    insert_capture_run(
        cur,
        run_id,
        captured_at,
        "benefit automation candidate generator",
        "import_script",
        "",
        "Generate supervised action opportunities from latest benefit usage state.",
    )

    rows = list(
        cur.execute(
            """
            SELECT *
            FROM v_latest_benefit_status
            WHERE status_code IN ('unused', 'not_triggered', 'almost_used_up', 'partial')
              AND (remaining_amount_cents IS NULL OR remaining_amount_cents > 0)
            """
        )
    )
    for row in rows:
        status = row["status_code"]
        is_spend_threshold = row["benefit_kind"] == "spend_tracker" or "spend" in (row["period_label"] or "").lower()
        if is_spend_threshold:
            priority = "low"
        elif status in {"unused", "not_triggered"}:
            priority = "high"
        elif status == "almost_used_up":
            priority = "cleanup"
        else:
            priority = "medium"
        opportunity_type = "spend_threshold" if is_spend_threshold or status == "not_triggered" else "remaining_credit"
        summary = (
            f"{row['owner_label']} / {row['card_label']}: {row['benefit_name']} "
            f"has {row['remaining_display']} remaining for {row['period_label']}."
        )
        cur.execute(
            """
            INSERT OR REPLACE INTO benefit_action_opportunity(
              opportunity_id, run_id, card_benefit_id, rule_id, opportunity_type, priority,
              opportunity_state, estimated_value_cents, action_summary, requires_user_confirmation
            ) VALUES (?, ?, ?, NULL, ?, ?, 'open', ?, ?, 1)
            """,
            (
                stable_id("opp", row["card_benefit_id"], row["period_label"], row["status_code"], captured_at),
                run_id,
                row["card_benefit_id"],
                opportunity_type,
                priority,
                row["remaining_amount_cents"],
                summary,
            ),
        )

    conn.commit()
    return {"automation_opportunities": len(rows)}


def build_database(
    schema_path: Path,
    csv_path: Path,
    amex_note_path: Path,
    output_path: Path,
    captured_at: str,
    owner_prefixes: dict[str, str],
) -> dict[str, int]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=output_path.name, suffix=".tmp", dir=output_path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        conn = sqlite3.connect(temp_path)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(schema_path.read_text(encoding="utf-8"))
        summary: dict[str, int] = {}
        summary.update(import_csv_seed(conn, csv_path, captured_at, owner_prefixes))
        card_map, correction_summary = apply_amex_corrections(conn, amex_note_path, captured_at)
        summary.update(correction_summary)
        summary.update(import_amex_benefits(conn, amex_note_path, captured_at, card_map))
        summary.update(seed_action_opportunities(conn, captured_at))
        conn.close()
        os.replace(temp_path, output_path)
        output_path.chmod(0o444)
        return summary
    finally:
        if temp_path.exists():
            temp_path.unlink()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", required=True, type=Path)
    parser.add_argument("--seed-csv", required=True, type=Path)
    parser.add_argument("--amex-note", required=True, type=Path)
    parser.add_argument("--output-db", required=True, type=Path)
    parser.add_argument("--owner-prefix-map", type=Path)
    parser.add_argument("--captured-at", default="2026-06-22T12:00:00-07:00")
    args = parser.parse_args()

    owner_prefixes = DEFAULT_OWNER_PREFIXES
    if args.owner_prefix_map:
        owner_prefixes = json.loads(args.owner_prefix_map.read_text(encoding="utf-8"))

    summary = build_database(args.schema, args.seed_csv, args.amex_note, args.output_db, args.captured_at, owner_prefixes)
    for key in sorted(summary):
        print(f"{key}: {summary[key]}")
    print(f"output_db: {args.output_db}")


if __name__ == "__main__":
    main()
