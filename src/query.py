"""Flexible ad-hoc query CLI for consolidated *_transactions.csv files."""

from __future__ import annotations

import argparse
import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

INTERNAL_TRANSFER_KEYWORDS = (
    "umbuchung",
    "übertrag",
    "uebertrag",
    "eigenübertrag",
    "eigenuebertrag",
)


@dataclass(frozen=True)
class QueryTransaction:
    """Normalized transaction row loaded from consolidated or manual CSVs."""

    tx_id: str
    konto_iban: str
    konto_name: str
    buchungstag: str
    partner: str
    auftraggeber: str
    empfaenger: str
    gegenkonto_iban: str
    vorgang: str
    verwendungszweck: str
    kategorie: str
    betrag: Decimal
    waehrung: str
    quelldatei: str


@dataclass(frozen=True)
class QueryFilter:
    """Filter criteria for ad-hoc transaction queries."""

    jahr: int | None = None
    monat: str | None = None
    von: str | None = None
    bis: str | None = None
    suche: tuple[str, ...] = ()
    suche_und: bool = False
    ohne: tuple[str, ...] = ()
    ohne_umbuchungen: bool = False
    partner: str | None = None
    regex: re.Pattern[str] | None = None
    nur_ausgaben: bool = False
    nur_einnahmen: bool = False
    min_abs: Decimal | None = None
    betrag_min: Decimal | None = None
    betrag_max: Decimal | None = None
    konto: str | None = None


@dataclass(frozen=True)
class GroupRow:
    """Aggregated summary row for --group-by output."""

    gruppe: str
    anzahl: int
    einnahmen: Decimal
    ausgaben: Decimal
    netto: Decimal


@dataclass(frozen=True)
class SummaryStats:
    """Totals over a set of matching transactions."""

    anzahl: int
    einnahmen: Decimal
    ausgaben: Decimal
    netto: Decimal


def _parse_decimal_arg(value: str) -> Decimal:
    cleaned = value.strip().replace(",", ".")
    try:
        return Decimal(cleaned)
    except (InvalidOperation, AttributeError) as exc:
        raise argparse.ArgumentTypeError(f"Ungültiger Betrag: {value!r}") from exc


def _validate_iso_date(value: str) -> str:
    cleaned = value.strip()
    try:
        date.fromisoformat(cleaned)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Ungültiges Datum {value!r} (erwartet: YYYY-MM-DD)."
        ) from exc
    return cleaned


def _validate_month(value: str) -> str:
    cleaned = value.strip()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", cleaned):
        raise argparse.ArgumentTypeError(
            f"Ungültiger Monat {value!r} (erwartet: YYYY-MM, z. B. 2024-03)."
        )
    return cleaned


def _parse_csv_decimal(value: str) -> Decimal:
    cleaned = (value or "0").strip()
    if "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Ungültiger Betrag in CSV: {value!r}") from exc


def _normalize_iban(value: str) -> str:
    return value.replace(" ", "").upper()


def _extract_partner(row: dict[str, str]) -> str:
    """Return the external booking partner, avoiding the own account holder name."""
    ag = " ".join((row.get("auftraggeber") or "").split())
    empf = " ".join((row.get("empfaenger") or "").split())
    konto_name = " ".join((row.get("konto_name") or "").split())
    if ag and konto_name and ag.casefold() == konto_name.casefold() and empf:
        return empf
    if empf and konto_name and empf.casefold() == konto_name.casefold() and ag:
        return ag
    return empf or ag or "(ohne Partner)"


def discover_transaction_csvs(inputs: list[Path]) -> list[Path]:
    """Resolve input files or directories into sorted *_transactions.csv paths."""
    found: list[Path] = []
    seen: set[Path] = set()
    for item in inputs:
        if item.is_dir():
            candidates = sorted(item.rglob("*_transactions.csv"))
        elif item.is_file():
            candidates = [item]
        else:
            raise FileNotFoundError(f"Eingabepfad nicht gefunden: {item}")
        for path in candidates:
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(path)
    if not found:
        raise FileNotFoundError("Keine *_transactions.csv-Dateien gefunden.")
    return found


def load_transactions(csv_paths: list[Path]) -> list[QueryTransaction]:
    """Load transactions from consolidated *_transactions.csv or compatible manual CSVs."""
    items: list[QueryTransaction] = []
    for path in csv_paths:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for idx, row in enumerate(reader, start=1):
                buchungstag = (row.get("buchungstag") or "").strip()
                if not buchungstag:
                    continue
                betrag = _parse_csv_decimal(row.get("betrag") or "0")
                konto_iban = (row.get("konto_iban") or "").strip()
                konto_name = (row.get("konto_name") or "").strip()
                auftraggeber = " ".join((row.get("auftraggeber") or "").split())
                empfaenger = " ".join((row.get("empfaenger") or "").split())
                partner = _extract_partner(row)
                items.append(
                    QueryTransaction(
                        tx_id=(row.get("tx_id") or f"{path.stem}-{idx}").strip(),
                        konto_iban=konto_iban,
                        konto_name=konto_name,
                        buchungstag=buchungstag,
                        partner=partner,
                        auftraggeber=auftraggeber,
                        empfaenger=empfaenger,
                        gegenkonto_iban=(row.get("gegenkonto_iban") or "").strip(),
                        vorgang=" ".join((row.get("vorgang") or "").split()),
                        verwendungszweck=" ".join((row.get("verwendungszweck") or "").split()),
                        kategorie=" ".join((row.get("kategorie") or "").split()),
                        betrag=betrag,
                        waehrung=(row.get("waehrung") or "EUR").strip() or "EUR",
                        quelldatei=(row.get("quelldatei") or path.name).strip(),
                    )
                )
    return items


def _haystack(tx: QueryTransaction) -> str:
    return " ".join(
        [
            tx.partner,
            tx.auftraggeber,
            tx.empfaenger,
            tx.verwendungszweck,
            tx.vorgang,
            tx.kategorie,
            tx.konto_name,
        ]
    ).casefold()


def _is_internal_transfer(tx: QueryTransaction, own_ibans: set[str], text_lower: str) -> bool:
    gegen = _normalize_iban(tx.gegenkonto_iban)
    if gegen and gegen in own_ibans:
        return True
    return any(keyword in text_lower for keyword in INTERNAL_TRANSFER_KEYWORDS)


def filter_transactions(
    transactions: list[QueryTransaction],
    flt: QueryFilter,
) -> list[QueryTransaction]:
    """Apply all configured filters to a list of loaded transactions."""
    year_prefix = f"{flt.jahr}-" if flt.jahr is not None else None
    month_prefix = f"{flt.monat}-" if flt.monat is not None else None
    konto_needle = flt.konto.strip().casefold() if flt.konto else None
    partner_needle = flt.partner.strip().casefold() if flt.partner else None
    suche_terms = tuple(t.strip().casefold() for t in flt.suche if t.strip())
    ohne_terms = tuple(t.strip().casefold() for t in flt.ohne if t.strip())

    own_ibans = {
        _normalize_iban(tx.konto_iban)
        for tx in transactions
        if tx.konto_iban.strip()
    }

    matched: list[QueryTransaction] = []
    for tx in transactions:
        if year_prefix and not tx.buchungstag.startswith(year_prefix):
            continue
        if month_prefix and not tx.buchungstag.startswith(month_prefix):
            continue
        if flt.von and tx.buchungstag < flt.von:
            continue
        if flt.bis and tx.buchungstag > flt.bis:
            continue

        if flt.nur_ausgaben and tx.betrag >= Decimal("0"):
            continue
        if flt.nur_einnahmen and tx.betrag <= Decimal("0"):
            continue
        if flt.min_abs is not None and abs(tx.betrag) < flt.min_abs:
            continue
        if flt.betrag_min is not None and tx.betrag < flt.betrag_min:
            continue
        if flt.betrag_max is not None and tx.betrag > flt.betrag_max:
            continue

        if konto_needle:
            konto_hay = f"{tx.konto_iban} {tx.konto_name}".casefold()
            if konto_needle not in konto_hay:
                continue

        if partner_needle:
            partner_hay = f"{tx.partner} {tx.empfaenger} {tx.auftraggeber}".casefold()
            if partner_needle not in partner_hay:
                continue

        text_lower = _haystack(tx)

        if flt.ohne_umbuchungen and _is_internal_transfer(tx, own_ibans, text_lower):
            continue

        if ohne_terms and any(term in text_lower for term in ohne_terms):
            continue

        if suche_terms:
            if flt.suche_und:
                if not all(term in text_lower for term in suche_terms):
                    continue
            else:
                if not any(term in text_lower for term in suche_terms):
                    continue

        if flt.regex is not None and flt.regex.search(text_lower) is None:
            continue

        matched.append(tx)

    return matched


def summarize_transactions(transactions: list[QueryTransaction]) -> SummaryStats:
    """Compute count, income, expense, and net totals."""
    einnahmen = Decimal("0.00")
    ausgaben = Decimal("0.00")
    for tx in transactions:
        if tx.betrag > Decimal("0"):
            einnahmen += tx.betrag
        elif tx.betrag < Decimal("0"):
            ausgaben += tx.betrag
    return SummaryStats(
        anzahl=len(transactions),
        einnahmen=einnahmen,
        ausgaben=ausgaben,
        netto=einnahmen + ausgaben,
    )


def sort_transactions(
    transactions: list[QueryTransaction],
    sort_by: str = "datum",
) -> list[QueryTransaction]:
    """Return a sorted copy of transactions."""
    if sort_by == "betrag":
        return sorted(transactions, key=lambda tx: (tx.betrag, tx.buchungstag, tx.tx_id))
    if sort_by == "betrag-abs":
        return sorted(transactions, key=lambda tx: (-abs(tx.betrag), tx.buchungstag, tx.tx_id))
    return sorted(transactions, key=lambda tx: (tx.buchungstag, tx.tx_id))


def _konto_label(tx: QueryTransaction) -> str:
    if tx.konto_name and tx.konto_iban:
        if tx.konto_name.casefold() == tx.konto_iban.casefold():
            return tx.konto_iban
        return f"{tx.konto_name} ({tx.konto_iban})"
    return tx.konto_iban or tx.konto_name or "(ohne Konto)"


def _group_key(tx: QueryTransaction, group_by: str) -> str:
    if group_by == "monat":
        return tx.buchungstag[:7] if len(tx.buchungstag) >= 7 else "(ohne Datum)"
    if group_by == "jahr":
        return tx.buchungstag[:4] if len(tx.buchungstag) >= 4 else "(ohne Datum)"
    if group_by == "partner":
        return tx.partner or "(ohne Partner)"
    if group_by == "konto":
        return _konto_label(tx)
    if group_by == "vorgang":
        return tx.vorgang or "(ohne Vorgang)"
    raise ValueError(f"Unbekannte Gruppierung: {group_by!r}")


def group_transactions(
    transactions: list[QueryTransaction],
    group_by: str,
    sort_by: str | None = None,
) -> list[GroupRow]:
    """Aggregate transactions by the selected dimension."""
    buckets: dict[str, list[Decimal]] = defaultdict(list)
    for tx in transactions:
        buckets[_group_key(tx, group_by)].append(tx.betrag)

    rows: list[GroupRow] = []
    for key, amounts in buckets.items():
        einnahmen = sum((a for a in amounts if a > Decimal("0")), Decimal("0.00"))
        ausgaben = sum((a for a in amounts if a < Decimal("0")), Decimal("0.00"))
        rows.append(
            GroupRow(
                gruppe=key,
                anzahl=len(amounts),
                einnahmen=einnahmen,
                ausgaben=ausgaben,
                netto=einnahmen + ausgaben,
            )
        )

    effective_sort = sort_by
    if effective_sort is None:
        effective_sort = "gruppe" if group_by in {"monat", "jahr"} else "betrag-abs"

    if effective_sort in {"gruppe", "datum"}:
        rows.sort(key=lambda r: r.gruppe.casefold())
    elif effective_sort in {"betrag", "netto"}:
        rows.sort(key=lambda r: (r.netto, r.gruppe.casefold()))
    elif effective_sort == "betrag-abs":
        rows.sort(key=lambda r: (-abs(r.netto), r.gruppe.casefold()))
    elif effective_sort == "anzahl":
        rows.sort(key=lambda r: (-r.anzahl, r.gruppe.casefold()))
    else:
        rows.sort(key=lambda r: r.gruppe.casefold())
    return rows


def _truncate(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[: width - 1] + "…"


def _format_transactions_table(
    transactions: list[QueryTransaction],
    summary: SummaryStats,
    total_before_limit: int,
) -> str:
    lines = [
        f"{'Datum':<10}  {'Betrag':>10}  {'Konto':<18}  {'Partner':<26}  {'Verwendungszweck'}",
        "-" * 110,
    ]
    for tx in transactions:
        konto_short = tx.konto_name or tx.konto_iban
        zweck = tx.verwendungszweck or tx.vorgang or tx.kategorie
        lines.append(
            f"{tx.buchungstag:<10}  {tx.betrag:>10.2f}  "
            f"{_truncate(konto_short, 18):<18}  "
            f"{_truncate(tx.partner, 26):<26}  "
            f"{_truncate(zweck, 40)}"
        )
    lines.append("-" * 110)
    shown_note = (
        f" (angezeigt: {len(transactions)} von {total_before_limit})"
        if len(transactions) < total_before_limit
        else ""
    )
    lines.append(
        f"Treffer: {summary.anzahl}{shown_note} | "
        f"Einnahmen: {summary.einnahmen:.2f} EUR | "
        f"Ausgaben: {summary.ausgaben:.2f} EUR | "
        f"Netto: {summary.netto:.2f} EUR"
    )
    return "\n".join(lines)


def _format_groups_table(
    rows: list[GroupRow],
    group_by: str,
    summary: SummaryStats,
    total_groups: int,
) -> str:
    label = group_by.capitalize()
    lines = [
        f"{label:<40}  {'Anz':>5}  {'Einnahmen':>12}  {'Ausgaben':>12}  {'Netto':>12}",
        "-" * 89,
    ]
    for row in rows:
        lines.append(
            f"{_truncate(row.gruppe, 40):<40}  {row.anzahl:>5}  "
            f"{row.einnahmen:>12.2f}  {row.ausgaben:>12.2f}  {row.netto:>12.2f}"
        )
    lines.append("-" * 89)
    shown_note = (
        f" (Gruppen: {len(rows)} von {total_groups})"
        if len(rows) < total_groups
        else f" (Gruppen: {total_groups})"
    )
    lines.append(
        f"Treffer: {summary.anzahl}{shown_note} | "
        f"Einnahmen: {summary.einnahmen:.2f} EUR | "
        f"Ausgaben: {summary.ausgaben:.2f} EUR | "
        f"Netto: {summary.netto:.2f} EUR"
    )
    return "\n".join(lines)


def _style_header(ws: Any, col_count: int) -> None:
    from openpyxl.styles import Font, PatternFill

    fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    for idx in range(1, col_count + 1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = fill
        cell.font = font
    ws.freeze_panes = "A2"


def _autosize_columns(ws: Any, max_width: int = 50) -> None:
    from openpyxl.utils import get_column_letter

    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[col_letter].width = min(max(max_len + 2, 12), max_width)


def export_transactions(transactions: list[QueryTransaction], export_path: Path) -> Path:
    """Export matching transactions to .csv or .xlsx."""
    export_path.parent.mkdir(parents=True, exist_ok=True)
    suffix = export_path.suffix.lower()
    headers = [
        "buchungstag",
        "konto_iban",
        "konto_name",
        "partner",
        "auftraggeber",
        "empfaenger",
        "gegenkonto_iban",
        "vorgang",
        "verwendungszweck",
        "kategorie",
        "betrag",
        "waehrung",
        "tx_id",
        "quelldatei",
    ]
    if suffix == ".csv":
        with export_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL)
            writer.writerow(headers)
            for tx in transactions:
                writer.writerow(
                    [
                        tx.buchungstag,
                        tx.konto_iban,
                        tx.konto_name,
                        tx.partner,
                        tx.auftraggeber,
                        tx.empfaenger,
                        tx.gegenkonto_iban,
                        tx.vorgang,
                        tx.verwendungszweck,
                        tx.kategorie,
                        f"{tx.betrag:.2f}",
                        tx.waehrung,
                        tx.tx_id,
                        tx.quelldatei,
                    ]
                )
        return export_path

    if suffix == ".xlsx":
        from openpyxl import Workbook
        from openpyxl.utils import get_column_letter

        wb = Workbook()
        ws = wb.active
        ws.title = "Abfrage_Ergebnis"
        ws.append(headers)
        _style_header(ws, len(headers))
        for tx in transactions:
            ws.append(
                [
                    tx.buchungstag,
                    tx.konto_iban,
                    tx.konto_name,
                    tx.partner,
                    tx.auftraggeber,
                    tx.empfaenger,
                    tx.gegenkonto_iban,
                    tx.vorgang,
                    tx.verwendungszweck,
                    tx.kategorie,
                    float(tx.betrag),
                    tx.waehrung,
                    tx.tx_id,
                    tx.quelldatei,
                ]
            )
            ws.cell(row=ws.max_row, column=11).number_format = "#,##0.00"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(ws.max_row, 1)}"
        _autosize_columns(ws)
        wb.save(export_path)
        return export_path

    raise ValueError(
        f"Nicht unterstütztes Exportformat {suffix!r} (erlaubt: .csv oder .xlsx)."
    )


def export_groups(
    rows: list[GroupRow],
    group_by: str,
    export_path: Path,
) -> Path:
    """Export grouped summary rows to .csv or .xlsx."""
    export_path.parent.mkdir(parents=True, exist_ok=True)
    suffix = export_path.suffix.lower()
    headers = [group_by, "anzahl", "einnahmen", "ausgaben", "netto"]

    if suffix == ".csv":
        with export_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL)
            writer.writerow(headers)
            for row in rows:
                writer.writerow(
                    [
                        row.gruppe,
                        row.anzahl,
                        f"{row.einnahmen:.2f}",
                        f"{row.ausgaben:.2f}",
                        f"{row.netto:.2f}",
                    ]
                )
        return export_path

    if suffix == ".xlsx":
        from openpyxl import Workbook
        from openpyxl.utils import get_column_letter

        wb = Workbook()
        ws = wb.active
        ws.title = f"Gruppe_{group_by}"
        ws.append([group_by.capitalize(), "Anzahl", "Einnahmen (EUR)", "Ausgaben (EUR)", "Netto (EUR)"])
        _style_header(ws, len(headers))
        for row in rows:
            ws.append(
                [
                    row.gruppe,
                    row.anzahl,
                    float(row.einnahmen),
                    float(row.ausgaben),
                    float(row.netto),
                ]
            )
            for col_idx in (3, 4, 5):
                ws.cell(row=ws.max_row, column=col_idx).number_format = "#,##0.00"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(ws.max_row, 1)}"
        _autosize_columns(ws)
        wb.save(export_path)
        return export_path

    raise ValueError(
        f"Nicht unterstütztes Exportformat {suffix!r} (erlaubt: .csv oder .xlsx)."
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ad-hoc-Abfragen und Auswertungen auf konsolidierten *_transactions.csv-Dateien."
    )
    parser.add_argument(
        "--input",
        required=True,
        nargs="+",
        type=Path,
        help="Eine oder mehrere *_transactions.csv-Dateien (oder kompatible CSVs) bzw. Ordner.",
    )
    parser.add_argument("--jahr", type=int, default=None, help="Filter auf Buchungsjahr (z. B. 2024).")
    parser.add_argument(
        "--monat",
        type=_validate_month,
        default=None,
        help="Filter auf Monat im Format YYYY-MM (z. B. 2024-03).",
    )
    parser.add_argument(
        "--von",
        type=_validate_iso_date,
        default=None,
        help="Startdatum inklusiv (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--bis",
        type=_validate_iso_date,
        default=None,
        help="Enddatum inklusiv (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--suche",
        nargs="+",
        default=[],
        help="Ein oder mehrere Suchbegriffe (standardmäßig ODER-verknüpft, case-insensitive).",
    )
    parser.add_argument(
        "--suche-und",
        action="store_true",
        help="Verknüpft mehrere --suche-Begriffe mit UND statt ODER.",
    )
    parser.add_argument(
        "--ohne",
        "--exclude",
        dest="ohne",
        nargs="+",
        default=[],
        help="Schließt Buchungen aus, die einen dieser Begriffe enthalten.",
    )
    parser.add_argument(
        "--ohne-umbuchungen",
        action="store_true",
        help="Blendet interne Umbuchungen (eigene IBANs oder Umbuchungs-Schlagwörter) aus.",
    )
    parser.add_argument(
        "--partner",
        default=None,
        help="Case-insensitive Teilstring-Suche in Partner / Empfänger / Auftraggeber.",
    )
    parser.add_argument(
        "--regex",
        default=None,
        help="Regulärer Ausdruck (case-insensitive) über Partner, Zweck, Vorgang und Kategorie.",
    )

    dir_group = parser.add_mutually_exclusive_group()
    dir_group.add_argument(
        "--nur-ausgaben",
        action="store_true",
        help="Nur Ausgaben (betrag < 0).",
    )
    dir_group.add_argument(
        "--nur-einnahmen",
        action="store_true",
        help="Nur Einnahmen (betrag > 0).",
    )

    parser.add_argument(
        "--min-abs",
        type=_parse_decimal_arg,
        default=None,
        help="Mindestbetrag nach Absolutwert in EUR (z. B. 100 für >= 100 EUR).",
    )
    parser.add_argument(
        "--betrag-min",
        type=_parse_decimal_arg,
        default=None,
        help="Minimaler signierter Betrag in EUR (betrag >= Wert).",
    )
    parser.add_argument(
        "--betrag-max",
        type=_parse_decimal_arg,
        default=None,
        help="Maximaler signierter Betrag in EUR (betrag <= Wert).",
    )
    parser.add_argument(
        "--konto",
        default=None,
        help="Filter auf Konto (Teil der IBAN oder des Kontonamens).",
    )
    parser.add_argument(
        "--group-by",
        choices=["monat", "jahr", "partner", "konto", "vorgang"],
        default=None,
        help="Gruppiert Ergebnisse nach Monat, Jahr, Partner, Konto oder Vorgang.",
    )
    parser.add_argument(
        "--sort",
        choices=["datum", "betrag", "betrag-abs", "anzahl", "netto", "gruppe"],
        default=None,
        help="Sortierung der Ausgabe (Einzelbuchungen: datum/betrag/betrag-abs; Gruppen: gruppe/anzahl/netto/betrag-abs).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Begrenzt die Anzahl angezeigter (und exportierter) Zeilen, z. B. für Top-N.",
    )
    parser.add_argument(
        "--export",
        type=Path,
        default=None,
        help="Optionaler Exportpfad (.csv oder .xlsx).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.limit is not None and args.limit < 1:
        parser.error("--limit muss >= 1 sein.")

    compiled_regex: re.Pattern[str] | None = None
    if args.regex:
        try:
            compiled_regex = re.compile(args.regex, re.IGNORECASE)
        except re.error as exc:
            parser.error(f"Ungültiger regulärer Ausdruck in --regex: {exc}")

    csv_paths = discover_transaction_csvs(args.input)
    all_transactions = load_transactions(csv_paths)

    flt = QueryFilter(
        jahr=args.jahr,
        monat=args.monat,
        von=args.von,
        bis=args.bis,
        suche=tuple(args.suche),
        suche_und=args.suche_und,
        ohne=tuple(args.ohne),
        ohne_umbuchungen=args.ohne_umbuchungen,
        partner=args.partner,
        regex=compiled_regex,
        nur_ausgaben=args.nur_ausgaben,
        nur_einnahmen=args.nur_einnahmen,
        min_abs=args.min_abs,
        betrag_min=args.betrag_min,
        betrag_max=args.betrag_max,
        konto=args.konto,
    )

    matched = filter_transactions(all_transactions, flt)
    summary = summarize_transactions(matched)

    if args.group_by:
        groups = group_transactions(matched, args.group_by, sort_by=args.sort)
        total_groups = len(groups)
        displayed_groups = groups[: args.limit] if args.limit is not None else groups
        print(_format_groups_table(displayed_groups, args.group_by, summary, total_groups))
        if args.export is not None:
            out = export_groups(displayed_groups, args.group_by, args.export)
            print(f"Exportiert nach: {out}")
        return 0

    sort_key = args.sort or "datum"
    ordered = sort_transactions(matched, sort_by=sort_key)
    displayed = ordered[: args.limit] if args.limit is not None else ordered
    print(_format_transactions_table(displayed, summary, len(ordered)))
    if args.export is not None:
        out = export_transactions(displayed, args.export)
        print(f"Exportiert nach: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
