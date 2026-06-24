#!/usr/bin/env python3
"""Import an Obsidian Amex benefit audit note into the reviewed SQLite schema."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sqlite3
import tempfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path


STATUS_MAP = {
    "\u2705": "used_up",
    "\U0001f7e0": "almost_used_up",
    "\U0001f7e1": "partial",
    "\u2b1c": "unused",
    "\U0001f4c8": "not_triggered",
    "\u2753": "unknown",
    "\U0001f6ab": "portal_blocker",
}


@dataclass(frozen=True)
class BenefitRow:
    owner: str
    card_label: str
    product_name: str
    last_digits: str | None
    status_symbol: str
    benefit_name: str
    period_label: str
    used_text: str
    remaining_text: str
    notes: str


def slugify(value: str, max_len: int = 80) -> str:
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    value = re.sub(r"_+", "_", value).strip("_")
    return value[:max_len] or "unknown"


def stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha1("\x1f".join(parts).encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{digest}"


def split_markdown_row(line: str) -> list[str]:
    cells = line.strip().strip("|").split("|")
    return [cell.strip() for cell in cells]


def is_separator_row(line: str) -> bool:
    return bool(re.match(r"^\|\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?$", line.strip()))


def parse_card_heading(heading: str) -> tuple[str, str | None, str]:
    last_match = re.search(r"(\d{4,5})\s*$", heading)
    last_digits = last_match.group(1) if last_match else None
    product_name = heading
    if last_digits:
        product_name = re.sub(r"\s+[^A-Za-z0-9\s]*(\d{4,5})\s*$", "", heading).strip()
    return product_name, last_digits, heading


def parse_money_to_cents(text: str) -> int | None:
    match = re.search(r"\$?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", text.replace(",", ""))
    if not match:
        return None
    try:
        value = Decimal(match.group(1))
    except InvalidOperation:
        return None
    return int((value * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def parse_used_limit(used_text: str) -> tuple[int | None, int | None]:
    amounts = re.findall(r"\$?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", used_text.replace(",", ""))
    if not amounts:
        return None, None
    values: list[int] = []
    for amount in amounts[:2]:
        try:
            values.append(int((Decimal(amount) * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)))
        except InvalidOperation:
            pass
    if not values:
        return None, None
    if len(values) == 1:
        return values[0], None
    return values[0], values[1]


def status_code(status_symbol: str, period_label: str, notes: str) -> str:
    code = STATUS_MAP.get(status_symbol.strip(), "unknown")
    if code == "unused" and ("not triggered" in notes.lower() or "spend" in period_label.lower()):
        return "not_triggered"
    return code


def period_type(period_label: str) -> str:
    label = period_label.lower()
    if "month" in label:
        return "monthly"
    if "quarter" in label:
        return "quarterly"
    if "half" in label or "semi" in label:
        return "semiannual"
    if "4-year" in label or "four-year" in label:
        return "multi_year"
    if "cardmember" in label:
        return "cardmember_year"
    if "ongoing" in label or "program benefit" in label or "eligible stay" in label:
        return "ongoing"
    if "annual" in label or "year" in label:
        return "annual"
    return "unknown"


def cadence(period_label: str) -> str:
    label = period_label.lower()
    if "eligible stay" in label:
        return "per_stay"
    return period_type(period_label)


def category_for(benefit_name: str, product_name: str, period_label: str) -> str:
    text = f"{benefit_name} {product_name} {period_label}".lower()
    if any(term in text for term in ["airline", "flight credit", "delta ", "rideshare"]):
        return "Airline, Flight, And Delta Credits"
    if any(term in text for term in ["hotel", "resort", "hilton", "marriott", "lodging", "stays"]):
        return "Hotel, Resort, And Lodging Credits"
    if any(term in text for term in ["resy", "saks", "digital", "lululemon", "equinox", "walmart", "oura", "uber", "dining"]):
        return "Dining, Retail, And Lifestyle Credits"
    if any(term in text for term in ["indeed", "adobe", "dell", "wireless", "chatgpt", "one ap"]):
        return "Business Services And Spend Credits"
    if any(term in text for term in ["centurion", "lounge", "free night", "earned choice", "elite", "leaders club", "status"]):
        return "Free Night, Lounge, And Status"
    if any(term in text for term in ["clear", "global entry", "tsa precheck"]):
        return "Travel Admin And Security Credits"
    return "Other Benefits"


def benefit_kind(benefit_name: str, period_label: str, notes: str, status: str) -> str:
    text = f"{benefit_name} {period_label} {notes}".lower()
    if "spend" in text or status == "\U0001f4c8":
        return "spend_tracker"
    if any(term in text for term in ["status", "elite", "leaders club", "dashboard"]):
        return "status_or_access"
    return "statement_credit"


def parse_benefit_rows(markdown: str) -> list[BenefitRow]:
    rows: list[BenefitRow] = []
    owner: str | None = None
    product_name: str | None = None
    last_digits: str | None = None
    card_label: str | None = None
    in_view_one = False
    in_table = False

    for raw_line in markdown.splitlines():
        line = raw_line.rstrip()
        if line.startswith("## "):
            in_view_one = line.strip() == "## View 1: By Account And Card"
            in_table = False
            continue
        if not in_view_one:
            continue
        if line.startswith("### "):
            owner = line[4:].strip()
            in_table = False
            continue
        if line.startswith("#### "):
            product_name, last_digits, card_label = parse_card_heading(line[5:].strip())
            in_table = False
            continue
        if not line.startswith("|"):
            in_table = False
            continue
        if is_separator_row(line):
            in_table = True
            continue
        cells = split_markdown_row(line)
        if cells[:6] == ["Status", "Benefit", "Period", "Used", "Remaining", "Notes"]:
            in_table = True
            continue
        if in_table and owner and product_name and card_label and len(cells) >= 6:
            rows.append(
                BenefitRow(
                    owner=owner,
                    card_label=card_label,
                    product_name=product_name,
                    last_digits=last_digits,
                    status_symbol=cells[0],
                    benefit_name=cells[1],
                    period_label=cells[2],
                    used_text=cells[3],
                    remaining_text=cells[4],
                    notes=cells[5],
                )
            )
    return rows


def parse_coverage(markdown: str) -> dict[tuple[str, str], str]:
    coverage: dict[tuple[str, str], str] = {}
    in_coverage = False
    for raw_line in markdown.splitlines():
        line = raw_line.rstrip()
        if line.startswith("## "):
            in_coverage = line.strip() == "## Coverage Snapshot"
            continue
        if not in_coverage or not line.startswith("|") or is_separator_row(line):
            continue
        cells = split_markdown_row(line)
        if cells[:3] == ["Account", "Live card", "Tracker status"]:
            continue
        if len(cells) >= 3:
            coverage[(cells[0], cells[1])] = cells[2]
    return coverage


def insert_rows(conn: sqlite3.Connection, rows: list[BenefitRow], coverage: dict[tuple[str, str], str], source_note: Path, captured_at: str) -> dict[str, int]:
    cur = conn.cursor()
    cur.execute("INSERT OR REPLACE INTO issuer(issuer_id, issuer_name) VALUES (?, ?)", ("amex", "American Express"))

    categories = sorted({category_for(r.benefit_name, r.product_name, r.period_label) for r in rows})
    for order, category in enumerate(categories, start=1):
        cur.execute(
            "INSERT OR REPLACE INTO benefit_category(category_id, category_name, sort_order) VALUES (?, ?, ?)",
            (slugify(category), category, order * 10),
        )

    for owner in sorted({r.owner for r in rows}):
        cur.execute(
            "INSERT OR REPLACE INTO account_owner(owner_id, display_label, notes) VALUES (?, ?, ?)",
            (slugify(owner), owner, "Imported from local Obsidian benefit audit note."),
        )

    for product in sorted({r.product_name for r in rows}):
        product_id = slugify(product)
        is_business = 1 if "business" in product.lower() or "corporate" in product.lower() else 0
        is_charge = 1 if "platinum" in product.lower() or "corporate" in product.lower() else 0
        cur.execute(
            """
            INSERT OR REPLACE INTO card_product(product_id, issuer_id, product_name, network, card_family, is_business, is_charge_card)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (product_id, "amex", product, "American Express", product, is_business, is_charge),
        )

    run_id = stable_id("run", str(source_note), captured_at)
    cur.execute(
        """
        INSERT OR REPLACE INTO capture_run(run_id, captured_at, source_system, source_mode, operator, scope_note, raw_artifact_path)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            captured_at,
            "Obsidian Amex benefit audit note",
            "manual_note",
            "codex_importer",
            "Migration of reviewed markdown benefit audit into SQLite source of truth.",
            str(source_note),
        ),
    )

    seen_cards: set[str] = set()
    seen_benefits: set[str] = set()
    seen_card_benefits: set[str] = set()
    benefit_rows = 0
    spend_rows = 0

    for row in rows:
        owner_id = slugify(row.owner)
        product_id = slugify(row.product_name)
        card_id = stable_id("card", row.owner, row.product_name, row.last_digits or row.card_label)
        if card_id not in seen_cards:
            tracker_status = coverage.get((row.owner, row.card_label))
            cur.execute(
                """
                INSERT OR REPLACE INTO card_instance(card_id, owner_id, product_id, display_label, last_digits, card_state)
                VALUES (?, ?, ?, ?, ?, 'live')
                """,
                (card_id, owner_id, product_id, row.card_label, row.last_digits),
            )
            if tracker_status:
                cur.execute(
                    """
                    INSERT OR REPLACE INTO benefit_note(note_id, run_id, card_benefit_id, note_type, note_text)
                    VALUES (?, ?, NULL, 'migration_note', ?)
                    """,
                    (stable_id("note", run_id, card_id, "coverage"), run_id, f"Coverage snapshot status: {tracker_status}"),
                )
            seen_cards.add(card_id)

        category = category_for(row.benefit_name, row.product_name, row.period_label)
        benefit_id = slugify(row.benefit_name)
        row_cadence = cadence(row.period_label)
        if row_cadence == "per_stay":
            definition_cadence = "per_stay"
        elif row_cadence in {"monthly", "quarterly", "semiannual", "annual", "multi_year", "cardmember_year", "ongoing"}:
            definition_cadence = row_cadence
        else:
            definition_cadence = "unknown"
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
        if row_period_type == "per_stay":
            row_period_type = "ongoing"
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
        benefit_rows += 1

        lower_text = f"{row.period_label} {row.notes}".lower()
        if used_cents is not None and limit_cents is not None and (
            row.status_symbol == "\U0001f4c8" or "spend" in lower_text or "trigger" in lower_text
        ):
            tracker_id = stable_id("trk", run_id, card_benefit_id, row.period_label, row.used_text)
            cur.execute(
                """
                INSERT OR REPLACE INTO spend_tracker_snapshot(
                  tracker_id, run_id, card_benefit_id, tracker_name, period_label,
                  spent_cents, threshold_cents, reward_description, tracker_text
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tracker_id,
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
            spend_rows += 1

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
        "owners": len({r.owner for r in rows}),
        "cards": len(seen_cards),
        "benefit_definitions": len(seen_benefits),
        "card_benefits": len(seen_card_benefits),
        "benefit_status_snapshots": benefit_rows,
        "spend_trackers": spend_rows,
    }


def create_database(schema_path: Path, source_note: Path, output_path: Path, captured_at: str) -> dict[str, int]:
    markdown = source_note.read_text(encoding="utf-8")
    rows = parse_benefit_rows(markdown)
    coverage = parse_coverage(markdown)
    if not rows:
        raise RuntimeError(f"No benefit rows parsed from {source_note}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=output_path.name, suffix=".tmp", dir=output_path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        conn = sqlite3.connect(temp_path)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(schema_path.read_text(encoding="utf-8"))
        summary = insert_rows(conn, rows, coverage, source_note, captured_at)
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
    parser.add_argument("--source-note", required=True, type=Path)
    parser.add_argument("--output-db", required=True, type=Path)
    parser.add_argument("--captured-at", default="2026-06-22T12:00:00-07:00")
    args = parser.parse_args()

    summary = create_database(args.schema, args.source_note, args.output_db, args.captured_at)
    for key in sorted(summary):
        print(f"{key}: {summary[key]}")
    print(f"output_db: {args.output_db}")


if __name__ == "__main__":
    main()
