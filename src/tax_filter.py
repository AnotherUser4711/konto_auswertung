"""Rule-based tax filter for consolidated *_transactions.csv files."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


@dataclass(frozen=True)
class TaxRule:
    """Single rule matching transactions into a tax category."""

    kategorie: str
    richtung: str
    begriffe: tuple[str, ...]
    regex: tuple[re.Pattern[str], ...]
    ibans: tuple[str, ...]


@dataclass(frozen=True)
class TaxConfig:
    """Parsed YAML configuration for tax filtering."""

    schwellenwert_pruefung_eur: Decimal
    ausschluss_begriffe: tuple[str, ...]
    regeln: tuple[TaxRule, ...]


@dataclass(frozen=True)
class TaxMatch:
    """Transaction matched by a tax rule."""

    steuer_kategorie: str
    treffer_muster: str
    tx_id: str
    konto_iban: str
    konto_name: str
    buchungstag: str
    empfaenger: str
    auftraggeber: str
    gegenkonto_iban: str
    vorgang: str
    verwendungszweck: str
    betrag: Decimal
    waehrung: str
    quelldatei: str


@dataclass(frozen=True)
class TaxFilterResult:
    """Complete output of a tax filtering run."""

    matches: list[TaxMatch]
    review_candidates: list[dict[str, Any]]
    total_rows_scanned: int
    jahr: int | None


def load_tax_config(rules_path: Path) -> TaxConfig:
    """Load and validate tax rules from a YAML file."""
    raw = yaml.safe_load(rules_path.read_text(encoding="utf-8")) or {}
    settings = raw.get("einstellungen") or {}
    threshold_raw = settings.get("schwellenwert_pruefung_eur", "100.00")
    threshold = Decimal(str(threshold_raw))
    ausschluss = tuple(
        str(term).strip().lower()
        for term in (settings.get("ausschluss_begriffe") or [])
        if str(term).strip()
    )

    rules: list[TaxRule] = []
    for entry in raw.get("regeln") or []:
        kategorie = str(entry["kategorie"]).strip()
        richtung = str(entry.get("richtung", "ausgabe")).strip().lower()
        if richtung not in {"ausgabe", "einnahme", "alle"}:
            raise ValueError(f"Ungültige Richtung {richtung!r} in Regel {kategorie!r}")
        begriffe = tuple(
            str(b).strip().lower() for b in (entry.get("begriffe") or []) if str(b).strip()
        )
        regex = tuple(
            re.compile(str(pattern), re.IGNORECASE)
            for pattern in (entry.get("regex") or [])
            if str(pattern).strip()
        )
        ibans = tuple(
            str(iban).replace(" ", "").upper()
            for iban in (entry.get("ibans") or [])
            if str(iban).strip()
        )
        rules.append(
            TaxRule(
                kategorie=kategorie,
                richtung=richtung,
                begriffe=begriffe,
                regex=regex,
                ibans=ibans,
            )
        )

    return TaxConfig(
        schwellenwert_pruefung_eur=threshold,
        ausschluss_begriffe=ausschluss,
        regeln=tuple(rules),
    )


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


def _parse_decimal(value: str) -> Decimal:
    try:
        return Decimal(value.strip())
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError(f"Ungültiger Betrag: {value!r}") from exc


def _matches_direction(betrag: Decimal, richtung: str) -> bool:
    if richtung == "ausgabe":
        return betrag < Decimal("0")
    if richtung == "einnahme":
        return betrag > Decimal("0")
    return True


def _match_rule(row: dict[str, str], betrag: Decimal, config: TaxConfig) -> tuple[str, str] | None:
    haystack = " ".join(
        [
            row.get("empfaenger", ""),
            row.get("auftraggeber", ""),
            row.get("verwendungszweck", ""),
            row.get("vorgang", ""),
        ]
    ).lower()
    gegenkonto_iban = row.get("gegenkonto_iban", "").replace(" ", "").upper()

    for excl in config.ausschluss_begriffe:
        if excl in haystack:
            return None

    for rule in config.regeln:
        if not _matches_direction(betrag, rule.richtung):
            continue
        if gegenkonto_iban and gegenkonto_iban in rule.ibans:
            return (rule.kategorie, f"iban:{gegenkonto_iban}")
        for term in rule.begriffe:
            if term in haystack:
                return (rule.kategorie, term)
        for pattern in rule.regex:
            if pattern.search(haystack):
                return (rule.kategorie, f"regex:{pattern.pattern}")
    return None


def filter_transactions(
    csv_paths: list[Path],
    config: TaxConfig,
    jahr: int | None = None,
    min_review_eur: Decimal | None = None,
) -> TaxFilterResult:
    """Scan consolidated transaction CSVs and collect tax matches + review candidates."""
    threshold = min_review_eur if min_review_eur is not None else config.schwellenwert_pruefung_eur
    year_prefix = f"{jahr}-" if jahr is not None else None

    matches: list[TaxMatch] = []
    review_candidates: list[dict[str, Any]] = []
    scanned = 0

    for csv_path in csv_paths:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                buchungstag = (row.get("buchungstag") or "").strip()
                if year_prefix and not buchungstag.startswith(year_prefix):
                    continue
                scanned += 1
                betrag = _parse_decimal(row.get("betrag", "0"))
                hit = _match_rule(row, betrag, config)
                if hit is not None:
                    kategorie, muster = hit
                    matches.append(
                        TaxMatch(
                            steuer_kategorie=kategorie,
                            treffer_muster=muster,
                            tx_id=row.get("tx_id", ""),
                            konto_iban=row.get("konto_iban", ""),
                            konto_name=row.get("konto_name", ""),
                            buchungstag=buchungstag,
                            empfaenger=row.get("empfaenger", ""),
                            auftraggeber=row.get("auftraggeber", ""),
                            gegenkonto_iban=row.get("gegenkonto_iban", ""),
                            vorgang=row.get("vorgang", ""),
                            verwendungszweck=row.get("verwendungszweck", ""),
                            betrag=betrag,
                            waehrung=row.get("waehrung", "EUR"),
                            quelldatei=row.get("quelldatei", csv_path.name),
                        )
                    )
                elif betrag <= -threshold:
                    haystack = " ".join(
                        [
                            row.get("empfaenger", ""),
                            row.get("auftraggeber", ""),
                            row.get("verwendungszweck", ""),
                            row.get("vorgang", ""),
                        ]
                    ).lower()
                    if not any(excl in haystack for excl in config.ausschluss_begriffe):
                        review_candidates.append(
                            {
                                "tx_id": row.get("tx_id", ""),
                                "konto_iban": row.get("konto_iban", ""),
                                "konto_name": row.get("konto_name", ""),
                                "buchungstag": buchungstag,
                                "empfaenger": row.get("empfaenger", ""),
                                "auftraggeber": row.get("auftraggeber", ""),
                                "verwendungszweck": row.get("verwendungszweck", ""),
                                "betrag": betrag,
                                "waehrung": row.get("waehrung", "EUR"),
                                "quelldatei": row.get("quelldatei", csv_path.name),
                            }
                        )

    matches.sort(key=lambda m: (m.steuer_kategorie, m.buchungstag, m.konto_iban, m.tx_id))
    review_candidates.sort(key=lambda r: (r["betrag"], r["buchungstag"]))
    return TaxFilterResult(
        matches=matches,
        review_candidates=review_candidates,
        total_rows_scanned=scanned,
        jahr=jahr,
    )


def export_tax_result(
    result: TaxFilterResult,
    output_dir: Path,
    prefix: str,
) -> dict[str, Path]:
    """Write tax matches CSV, Excel workbook, and JSON summary."""
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / f"{prefix}.csv"
    xlsx_path = output_dir / f"{prefix}.xlsx"
    report_path = output_dir / f"{prefix}_report.json"

    headers = [
        "steuer_kategorie",
        "treffer_muster",
        "tx_id",
        "konto_iban",
        "konto_name",
        "buchungstag",
        "empfaenger",
        "auftraggeber",
        "gegenkonto_iban",
        "vorgang",
        "verwendungszweck",
        "betrag",
        "waehrung",
        "quelldatei",
    ]

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL)
        writer.writerow(headers)
        for m in result.matches:
            writer.writerow(
                [
                    m.steuer_kategorie,
                    m.treffer_muster,
                    m.tx_id,
                    m.konto_iban,
                    m.konto_name,
                    m.buchungstag,
                    m.empfaenger,
                    m.auftraggeber,
                    m.gegenkonto_iban,
                    m.vorgang,
                    m.verwendungszweck,
                    f"{m.betrag:.2f}",
                    m.waehrung,
                    m.quelldatei,
                ]
            )

    summary_rows = _build_summary_rows(result.matches)
    _write_tax_excel(result, summary_rows, headers, xlsx_path)

    report_payload = {
        "jahr": result.jahr,
        "gepruefte_buchungen": result.total_rows_scanned,
        "treffer_anzahl": len(result.matches),
        "pruefkandidaten_anzahl": len(result.review_candidates),
        "kategorien": [
            {
                "steuer_kategorie": row["steuer_kategorie"],
                "konto_iban": row["konto_iban"],
                "anzahl": row["anzahl"],
                "summe": f"{row['summe']:.2f}",
            }
            for row in summary_rows
        ],
    }
    report_path.write_text(
        json.dumps(report_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"csv": csv_path, "xlsx": xlsx_path, "report": report_path}


def _build_summary_rows(matches: list[TaxMatch]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
    for m in matches:
        grouped[(m.steuer_kategorie, m.konto_iban)].append(m.betrag)
    rows = []
    for (kategorie, iban), amounts in sorted(grouped.items()):
        rows.append(
            {
                "steuer_kategorie": kategorie,
                "konto_iban": iban,
                "anzahl": len(amounts),
                "summe": sum(amounts, Decimal("0.00")),
            }
        )
    return rows


def _style_header(ws: Any, col_count: int) -> None:
    fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    for idx in range(1, col_count + 1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = fill
        cell.font = font
    ws.freeze_panes = "A2"


def _autosize_columns(ws: Any, max_width: int = 48) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[col_letter].width = min(max(max_len + 2, 12), max_width)


def _write_tax_excel(
    result: TaxFilterResult,
    summary_rows: list[dict[str, Any]],
    headers: list[str],
    xlsx_path: Path,
) -> None:
    wb = Workbook()

    ws_sum = wb.active
    ws_sum.title = "Zusammenfassung"
    ws_sum.append(["Steuer-Kategorie", "Konto-IBAN", "Anzahl", "Summe (EUR)"])
    _style_header(ws_sum, 4)
    for row in summary_rows:
        ws_sum.append(
            [row["steuer_kategorie"], row["konto_iban"], row["anzahl"], float(row["summe"])]
        )
        ws_sum.cell(row=ws_sum.max_row, column=4).number_format = "#,##0.00"
    _autosize_columns(ws_sum)

    ws_tx = wb.create_sheet(title="Steuer_Buchungen")
    ws_tx.append(headers)
    _style_header(ws_tx, len(headers))
    for m in result.matches:
        ws_tx.append(
            [
                m.steuer_kategorie,
                m.treffer_muster,
                m.tx_id,
                m.konto_iban,
                m.konto_name,
                m.buchungstag,
                m.empfaenger,
                m.auftraggeber,
                m.gegenkonto_iban,
                m.vorgang,
                m.verwendungszweck,
                float(m.betrag),
                m.waehrung,
                m.quelldatei,
            ]
        )
        ws_tx.cell(row=ws_tx.max_row, column=12).number_format = "#,##0.00"
    ws_tx.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(ws_tx.max_row, 1)}"
    _autosize_columns(ws_tx)

    ws_rev = wb.create_sheet(title="Grosse_Ausgaben_Pruefen")
    rev_headers = [
        "tx_id",
        "konto_iban",
        "konto_name",
        "buchungstag",
        "empfaenger",
        "auftraggeber",
        "verwendungszweck",
        "betrag",
        "waehrung",
        "quelldatei",
    ]
    ws_rev.append(rev_headers)
    _style_header(ws_rev, len(rev_headers))
    for item in result.review_candidates:
        ws_rev.append(
            [
                item["tx_id"],
                item["konto_iban"],
                item["konto_name"],
                item["buchungstag"],
                item["empfaenger"],
                item["auftraggeber"],
                item["verwendungszweck"],
                float(item["betrag"]),
                item["waehrung"],
                item["quelldatei"],
            ]
        )
        ws_rev.cell(row=ws_rev.max_row, column=8).number_format = "#,##0.00"
    ws_rev.auto_filter.ref = f"A1:{get_column_letter(len(rev_headers))}{max(ws_rev.max_row, 1)}"
    _autosize_columns(ws_rev)

    wb.save(xlsx_path)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Filter consolidated *_transactions.csv files for tax-relevant bookings."
    )
    parser.add_argument(
        "--input",
        required=True,
        nargs="+",
        type=Path,
        help="One or more *_transactions.csv files or directories containing them.",
    )
    parser.add_argument(
        "--rules",
        default=Path("config/steuer_regeln.yaml"),
        type=Path,
        help="Path to YAML rule file (default: config/steuer_regeln.yaml).",
    )
    parser.add_argument(
        "--jahr",
        type=int,
        default=None,
        help="Optional tax year filter (e.g. 2024).",
    )
    parser.add_argument(
        "--output-dir",
        default=Path("output/steuer"),
        type=Path,
        help="Output directory for tax files (default: output/steuer).",
    )
    parser.add_argument(
        "--prefix",
        default=None,
        help="Output filename prefix (default: steuer_<jahr> or steuer).",
    )
    parser.add_argument(
        "--min-review-eur",
        type=Decimal,
        default=None,
        help="Override threshold in EUR for uncategorized large expenses.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    config = load_tax_config(args.rules)
    csv_paths = discover_transaction_csvs(args.input)
    result = filter_transactions(
        csv_paths=csv_paths,
        config=config,
        jahr=args.jahr,
        min_review_eur=args.min_review_eur,
    )
    prefix = args.prefix or (f"steuer_{args.jahr}" if args.jahr is not None else "steuer")
    written = export_tax_result(result, args.output_dir, prefix)

    print(f"Input files: {len(csv_paths)}")
    print(f"Scanned rows: {result.total_rows_scanned}")
    print(f"Tax matches: {len(result.matches)}")
    print(f"Review candidates: {len(result.review_candidates)}")
    for kind, path in written.items():
        print(f"  Wrote {kind}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
