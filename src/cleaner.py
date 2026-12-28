"""Deduplication, balance-segment verification, and export of parsed bank CSVs."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from src.parser import ParsedStatementFile, ParsedTransaction, parse_csv_file


@dataclass(frozen=True)
class CleanTransaction:
    """Deduplicated transaction enriched with deterministic ID and segment balance."""

    tx_id: str
    konto_iban: str
    konto_name: str
    segment_id: int
    buchungstag: date
    valuta: date | None
    valuta_raw: str
    auftraggeber: str
    empfaenger: str
    gegenkonto_iban: str
    gegenkonto_bic: str
    gegenkonto_nr: str
    gegenkonto_blz: str
    vorgang: str
    verwendungszweck: str
    kundenreferenz: str
    waehrung: str
    betrag: Decimal
    betrag_cent: int
    laufender_saldo: Decimal | None
    quelldatei: str
    vorkommen_in_dateien: int


@dataclass(frozen=True)
class BalanceGap:
    """Detected missing period between two statement files."""

    konto_iban: str
    nach_datei: str
    bis_datum: date
    saldo_vor_luecke: Decimal
    vor_datei: str
    ab_datum: date
    saldo_nach_luecke: Decimal
    fehlender_nettoumsatz: Decimal


@dataclass(frozen=True)
class SegmentSummary:
    """Contiguous statement segment with exact balance reconciliation."""

    konto_iban: str
    segment_id: int
    start_datum: date
    end_datum: date
    anfangssaldo: Decimal
    endsaldo: Decimal
    transaktionen_anzahl: int
    umsatz_summe: Decimal
    rechnerischer_endsaldo: Decimal
    saldo_stimmt: bool
    dateien: list[str]


@dataclass
class CleaningResult:
    """Complete result of cleaning and deduplicating one input directory."""

    transactions: list[CleanTransaction]
    file_summaries: list[dict[str, Any]]
    segments: list[SegmentSummary]
    gaps: list[BalanceGap]
    warnings: list[str]
    raw_tx_count: int
    deduped_tx_count: int
    duplicate_rows_removed: int


def _tx_signature(tx: ParsedTransaction) -> tuple[Any, ...]:
    return (
        tx.konto_iban,
        tx.buchungstag.isoformat(),
        tx.valuta_raw,
        tx.betrag_cent,
        tx.auftraggeber,
        tx.empfaenger,
        tx.gegenkonto_iban,
        tx.gegenkonto_nr,
        tx.vorgang,
        tx.verwendungszweck,
        tx.kundenreferenz,
        tx.waehrung,
    )


def _compute_tx_id(signature: tuple[Any, ...], occ_idx: int) -> str:
    payload = json.dumps([*signature, occ_idx], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _build_segments(
    statements: list[ParsedStatementFile],
) -> tuple[list[tuple[int, date | None, date | None, Decimal | None, Decimal | None, list[ParsedStatementFile]]], list[BalanceGap]]:
    """Group statement files of one account into contiguous balance segments."""
    with_bounds = [s for s in statements if s.anfangssaldo is not None and s.endsaldo is not None]
    without_bounds = [s for s in statements if s.anfangssaldo is None or s.endsaldo is None]

    # Sort chronologically by start date, then end date, then filename
    ordered = sorted(
        with_bounds,
        key=lambda s: (
            s.anfangssaldo_datum or date.min,
            s.endsaldo_datum or date.min,
            s.path.name,
        ),
    )

    segments: list[list[ParsedStatementFile]] = []
    gaps: list[BalanceGap] = []

    for stmt in ordered:
        if not segments:
            segments.append([stmt])
            continue

        curr_group = segments[-1]
        # Track the furthest end date and its statement inside the current segment
        furthest_stmt = max(curr_group, key=lambda s: (s.endsaldo_datum or date.min, s.path.name))
        furthest_end = furthest_stmt.endsaldo_datum
        stmt_start = stmt.anfangssaldo_datum

        overlaps_or_continues = (
            stmt_start is not None
            and furthest_end is not None
            and (
                stmt_start <= furthest_end
                or (
                    stmt.anfangssaldo == furthest_stmt.endsaldo
                    and (stmt_start - furthest_end).days <= 3
                )
            )
        )
        exact_continuation = (
            stmt.anfangssaldo == furthest_stmt.endsaldo
            and stmt_start is not None
            and furthest_end is not None
            and stmt_start >= furthest_end
        )

        if overlaps_or_continues or exact_continuation:
            curr_group.append(stmt)
        else:
            if (
                furthest_stmt.endsaldo is not None
                and stmt.anfangssaldo is not None
                and furthest_stmt.endsaldo_datum is not None
                and stmt.anfangssaldo_datum is not None
            ):
                gaps.append(
                    BalanceGap(
                        konto_iban=stmt.konto_iban,
                        nach_datei=furthest_stmt.path.name,
                        bis_datum=furthest_stmt.endsaldo_datum,
                        saldo_vor_luecke=furthest_stmt.endsaldo,
                        vor_datei=stmt.path.name,
                        ab_datum=stmt.anfangssaldo_datum,
                        saldo_nach_luecke=stmt.anfangssaldo,
                        fehlender_nettoumsatz=stmt.anfangssaldo - furthest_stmt.endsaldo,
                    )
                )
            segments.append([stmt])

    result: list[tuple[int, date | None, date | None, Decimal | None, Decimal | None, list[ParsedStatementFile]]] = []
    for seg_idx, group in enumerate(segments, start=1):
        first_stmt = min(group, key=lambda s: (s.anfangssaldo_datum or date.max, s.path.name))
        last_stmt = max(group, key=lambda s: (s.endsaldo_datum or date.min, s.path.name))
        result.append(
            (
                seg_idx,
                first_stmt.anfangssaldo_datum,
                last_stmt.endsaldo_datum,
                first_stmt.anfangssaldo,
                last_stmt.endsaldo,
                group,
            )
        )

    if without_bounds:
        seg_id = len(result) + 1
        result.append((seg_id, None, None, None, None, without_bounds))

    return result, gaps


def clean_directory(input_dir: Path) -> CleaningResult:
    """Parse, deduplicate, and balance-check all CSV files in input_dir."""
    csv_paths = sorted(input_dir.glob("*.csv"))
    if not csv_paths:
        raise FileNotFoundError(f"No CSV files found in {input_dir}")

    parsed_files = [parse_csv_file(p) for p in csv_paths]
    all_warnings: list[str] = []
    file_summaries: list[dict[str, Any]] = []
    raw_tx_count = 0

    for stmt in parsed_files:
        raw_tx_count += len(stmt.transactions)
        all_warnings.extend(stmt.warnings)
        dates = [t.buchungstag for t in stmt.transactions]
        file_summaries.append(
            {
                "datei": stmt.path.name,
                "format": stmt.format_name,
                "encoding": stmt.encoding,
                "konto_iban": stmt.konto_iban,
                "kontoinhaber": stmt.kontoinhaber,
                "roh_transaktionen": len(stmt.transactions),
                "von_datum": min(dates).isoformat() if dates else None,
                "bis_datum": max(dates).isoformat() if dates else None,
                "anfangssaldo": str(stmt.anfangssaldo) if stmt.anfangssaldo is not None else None,
                "endsaldo": str(stmt.endsaldo) if stmt.endsaldo is not None else None,
                "umsatz_summe": str(stmt.transaction_sum),
                "datei_saldo_stimmt": stmt.balance_matches,
            }
        )

    by_account: dict[str, list[ParsedStatementFile]] = {}
    for stmt in parsed_files:
        by_account.setdefault(stmt.konto_iban, []).append(stmt)

    cleaned_transactions: list[CleanTransaction] = []
    segment_summaries: list[SegmentSummary] = []
    all_gaps: list[BalanceGap] = []

    for iban in sorted(by_account):
        raw_segments, gaps = _build_segments(by_account[iban])
        all_gaps.extend(gaps)

        for seg_id, start_d, end_d, start_bal, end_bal, group in raw_segments:
            # Keep chronological within-file order by reversing descending exports
            unique_in_seg: dict[tuple[Any, ...], tuple[ParsedTransaction, int]] = {}
            seen_counts: Counter[tuple[Any, ...]] = Counter()
            ordered_keys: list[tuple[Any, ...]] = []

            for stmt in group:
                file_counter: Counter[tuple[Any, ...]] = Counter()
                # Process chronologically if descending
                tx_list = list(stmt.transactions)
                if len(tx_list) >= 2 and tx_list[0].buchungstag > tx_list[-1].buchungstag:
                    tx_list.reverse()

                for order_pos, tx in enumerate(tx_list):
                    sig = _tx_signature(tx)
                    file_counter[sig] += 1
                    key = (sig, file_counter[sig])
                    seen_counts[key] += 1
                    if key not in unique_in_seg:
                        unique_in_seg[key] = (tx, order_pos)
                        ordered_keys.append(key)

            # Sort chronologically by Buchungstag, preserving within-day file order
            seg_items = [
                (key, unique_in_seg[key][0], unique_in_seg[key][1]) for key in ordered_keys
            ]
            seg_items.sort(key=lambda item: (item[1].buchungstag, item[2], item[1].quelldatei, -item[1].quellzeile))

            running = start_bal
            seg_sum = Decimal("0.00")
            for key, tx, _ in seg_items:
                seg_sum += tx.betrag
                if running is not None:
                    running += tx.betrag
                sig, occ_idx = key
                cleaned_transactions.append(
                    CleanTransaction(
                        tx_id=_compute_tx_id(sig, occ_idx),
                        konto_iban=tx.konto_iban,
                        konto_name=tx.konto_name,
                        segment_id=seg_id,
                        buchungstag=tx.buchungstag,
                        valuta=tx.valuta,
                        valuta_raw=tx.valuta_raw,
                        auftraggeber=tx.auftraggeber,
                        empfaenger=tx.empfaenger,
                        gegenkonto_iban=tx.gegenkonto_iban,
                        gegenkonto_bic=tx.gegenkonto_bic,
                        gegenkonto_nr=tx.gegenkonto_nr,
                        gegenkonto_blz=tx.gegenkonto_blz,
                        vorgang=tx.vorgang,
                        verwendungszweck=tx.verwendungszweck,
                        kundenreferenz=tx.kundenreferenz,
                        waehrung=tx.waehrung,
                        betrag=tx.betrag,
                        betrag_cent=tx.betrag_cent,
                        laufender_saldo=running,
                        quelldatei=tx.quelldatei,
                        vorkommen_in_dateien=seen_counts[key],
                    )
                )

            if start_d is not None and end_d is not None and start_bal is not None and end_bal is not None:
                calc_end = start_bal + seg_sum
                segment_summaries.append(
                    SegmentSummary(
                        konto_iban=iban,
                        segment_id=seg_id,
                        start_datum=start_d,
                        end_datum=end_d,
                        anfangssaldo=start_bal,
                        endsaldo=end_bal,
                        transaktionen_anzahl=len(seg_items),
                        umsatz_summe=seg_sum,
                        rechnerischer_endsaldo=calc_end,
                        saldo_stimmt=(calc_end == end_bal),
                        dateien=[s.path.name for s in group],
                    )
                )

    return CleaningResult(
        transactions=cleaned_transactions,
        file_summaries=file_summaries,
        segments=segment_summaries,
        gaps=all_gaps,
        warnings=all_warnings,
        raw_tx_count=raw_tx_count,
        deduped_tx_count=len(cleaned_transactions),
        duplicate_rows_removed=raw_tx_count - len(cleaned_transactions),
    )


def split_cleaning_result_by_account(result: CleaningResult) -> dict[str, CleaningResult]:
    """Split a CleaningResult into one CleaningResult per konto_iban."""
    ibans = sorted(
        {f["konto_iban"] for f in result.file_summaries if f.get("konto_iban")}
        | {tx.konto_iban for tx in result.transactions if tx.konto_iban}
    )
    per_account: dict[str, CleaningResult] = {}
    for iban in ibans:
        acc_files = [f for f in result.file_summaries if f.get("konto_iban") == iban]
        acc_file_names = {f["datei"] for f in acc_files}
        acc_txs = [tx for tx in result.transactions if tx.konto_iban == iban]
        acc_segs = [seg for seg in result.segments if seg.konto_iban == iban]
        acc_gaps = [gap for gap in result.gaps if gap.konto_iban == iban]
        acc_warnings = [
            w for w in result.warnings if any(name in w for name in acc_file_names)
        ]
        acc_raw = sum(int(f["roh_transaktionen"]) for f in acc_files)
        per_account[iban] = CleaningResult(
            transactions=acc_txs,
            file_summaries=acc_files,
            segments=acc_segs,
            gaps=acc_gaps,
            warnings=acc_warnings,
            raw_tx_count=acc_raw,
            deduped_tx_count=len(acc_txs),
            duplicate_rows_removed=acc_raw - len(acc_txs),
        )
    return per_account


def export_cleaning_result(
    result: CleaningResult,
    output_dir: Path,
    prefix: str,
) -> dict[str, Path]:
    """Write cleaned CSV, gaps CSV, Excel workbook, and JSON summary report into output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / f"{prefix}_transactions.csv"
    actual_path = output_dir / f"{prefix}_actual.csv"
    homebank_path = output_dir / f"{prefix}_homebank.csv"
    gaps_path = output_dir / f"{prefix}_luecken.csv"
    xlsx_path = output_dir / f"{prefix}_transactions.xlsx"
    report_path = output_dir / f"{prefix}_report.json"

    headers = [
        "tx_id",
        "konto_iban",
        "konto_name",
        "segment_id",
        "buchungstag",
        "valuta",
        "valuta_raw",
        "auftraggeber",
        "empfaenger",
        "gegenkonto_iban",
        "gegenkonto_bic",
        "gegenkonto_nr",
        "gegenkonto_blz",
        "vorgang",
        "verwendungszweck",
        "kundenreferenz",
        "waehrung",
        "betrag",
        "betrag_cent",
        "laufender_saldo",
        "quelldatei",
        "vorkommen_in_dateien",
    ]

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL)
        writer.writerow(headers)
        for tx in result.transactions:
            writer.writerow(
                [
                    tx.tx_id,
                    tx.konto_iban,
                    tx.konto_name,
                    tx.segment_id,
                    tx.buchungstag.isoformat(),
                    tx.valuta.isoformat() if tx.valuta is not None else "",
                    tx.valuta_raw,
                    tx.auftraggeber,
                    tx.empfaenger,
                    tx.gegenkonto_iban,
                    tx.gegenkonto_bic,
                    tx.gegenkonto_nr,
                    tx.gegenkonto_blz,
                    tx.vorgang,
                    tx.verwendungszweck,
                    tx.kundenreferenz,
                    tx.waehrung,
                    f"{tx.betrag:.2f}",
                    tx.betrag_cent,
                    f"{tx.laufender_saldo:.2f}" if tx.laufender_saldo is not None else "",
                    tx.quelldatei,
                    tx.vorkommen_in_dateien,
                ]
            )

    _write_actual_csv(result.transactions, actual_path)
    _write_homebank_csv(result.transactions, homebank_path)
    _write_gaps_csv(result.gaps, gaps_path)
    _write_excel(result, headers, xlsx_path)

    report_payload = {
        "zusammenfassung": {
            "dateien_anzahl": len(result.file_summaries),
            "roh_transaktionen": result.raw_tx_count,
            "bereinigte_transaktionen": result.deduped_tx_count,
            "entfernte_duplikate": result.duplicate_rows_removed,
            "segmente_anzahl": len(result.segments),
            "luecken_anzahl": len(result.gaps),
            "warnungen_anzahl": len(result.warnings),
        },
        "segmente": [
            {
                **asdict(seg),
                "start_datum": seg.start_datum.isoformat(),
                "end_datum": seg.end_datum.isoformat(),
                "anfangssaldo": str(seg.anfangssaldo),
                "endsaldo": str(seg.endsaldo),
                "umsatz_summe": str(seg.umsatz_summe),
                "rechnerischer_endsaldo": str(seg.rechnerischer_endsaldo),
            }
            for seg in result.segments
        ],
        "luecken": [
            {
                **asdict(gap),
                "bis_datum": gap.bis_datum.isoformat(),
                "ab_datum": gap.ab_datum.isoformat(),
                "saldo_vor_luecke": str(gap.saldo_vor_luecke),
                "saldo_nach_luecke": str(gap.saldo_nach_luecke),
                "fehlender_nettoumsatz": str(gap.fehlender_nettoumsatz),
            }
            for gap in result.gaps
        ],
        "dateien": result.file_summaries,
        "warnungen": result.warnings,
    }
    report_path.write_text(
        json.dumps(report_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return {
        "csv": csv_path,
        "actual": actual_path,
        "homebank": homebank_path,
        "gaps": gaps_path,
        "xlsx": xlsx_path,
        "report": report_path,
    }


def _counterparty_name(tx: CleanTransaction) -> str:
    """Return the external counterparty, avoiding the own account holder name."""
    ag = " ".join(tx.auftraggeber.split())
    empf = " ".join(tx.empfaenger.split())
    konto_name = " ".join(tx.konto_name.split())
    if ag and konto_name and ag.casefold() == konto_name.casefold() and empf:
        return empf
    if empf and konto_name and empf.casefold() == konto_name.casefold() and ag:
        return ag
    if tx.betrag < Decimal("0"):
        return empf or ag
    return ag or empf


def _write_actual_csv(transactions: list[CleanTransaction], actual_path: Path) -> None:
    """Write a lean 4-column UTF-8 CSV tailored for Actual Budget import."""
    with actual_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL)
        writer.writerow(["Date", "Payee", "Notes", "Amount"])
        for tx in transactions:
            notes_parts = [p.strip() for p in (tx.vorgang, tx.verwendungszweck) if p.strip()]
            writer.writerow(
                [
                    tx.buchungstag.isoformat(),
                    _counterparty_name(tx),
                    " | ".join(notes_parts),
                    f"{tx.betrag:.2f}",
                ]
            )


def _sanitize_hb_field(value: str) -> str:
    return " ".join(value.replace(";", ",").split())


def _homebank_payment_code(vorgang: str) -> int:
    upper = vorgang.upper()
    if "LASTSCHRIFT" in upper or "ABBUCHUNG" in upper:
        return 11
    if "DAUERAUFTRAG" in upper:
        return 7
    if "GAA" in upper or "BAR" in upper or "GELDAUTOMAT" in upper:
        return 3
    if "KARTENZAHLUNG" in upper or "GIROCARD" in upper or "EC-" in upper:
        return 6
    if "KREDITKARTE" in upper or "VISA" in upper or "MASTERCARD" in upper:
        return 1
    if "GUTSCHRIFT" in upper or "ZINS" in upper or "RENTE" in upper or "LOHN" in upper:
        return 9
    if "UEBERWEISUNG" in upper or "ÜBERWEISUNG" in upper or "SEPA" in upper:
        return 8
    return 0


def _write_homebank_csv(transactions: list[CleanTransaction], homebank_path: Path) -> None:
    """Write transactions in HomeBank's 8-column semicolon CSV format (no header)."""
    with homebank_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";", quotechar='"', quoting=csv.QUOTE_MINIMAL)
        for tx in transactions:
            payee = _counterparty_name(tx)
            writer.writerow(
                [
                    tx.buchungstag.strftime("%d-%m-%Y"),
                    _homebank_payment_code(tx.vorgang),
                    _sanitize_hb_field(tx.vorgang),
                    _sanitize_hb_field(payee),
                    _sanitize_hb_field(tx.verwendungszweck),
                    f"{tx.betrag:.2f}",
                    "",
                    f"seg-{tx.segment_id}",
                ]
            )


def _write_gaps_csv(gaps: list[BalanceGap], gaps_path: Path) -> None:
    """Write detected balance gaps as a standalone UTF-8 CSV for review and processing."""
    gap_headers = [
        "luecke_id",
        "konto_iban",
        "nach_datei",
        "bis_datum",
        "saldo_vor_luecke",
        "vor_datei",
        "ab_datum",
        "saldo_nach_luecke",
        "fehlender_nettoumsatz",
        "fehlender_nettoumsatz_cent",
    ]
    with gaps_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL)
        writer.writerow(gap_headers)
        for idx, gap in enumerate(gaps, start=1):
            writer.writerow(
                [
                    idx,
                    gap.konto_iban,
                    gap.nach_datei,
                    gap.bis_datum.isoformat(),
                    f"{gap.saldo_vor_luecke:.2f}",
                    gap.vor_datei,
                    gap.ab_datum.isoformat(),
                    f"{gap.saldo_nach_luecke:.2f}",
                    f"{gap.fehlender_nettoumsatz:.2f}",
                    int(gap.fehlender_nettoumsatz * 100),
                ]
            )


def _write_excel(result: CleaningResult, headers: list[str], xlsx_path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Transaktionen"
    ws.append(headers)

    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    for tx in result.transactions:
        ws.append(
            [
                tx.tx_id,
                tx.konto_iban,
                tx.konto_name,
                tx.segment_id,
                tx.buchungstag,
                tx.valuta,
                tx.valuta_raw,
                tx.auftraggeber,
                tx.empfaenger,
                tx.gegenkonto_iban,
                tx.gegenkonto_bic,
                tx.gegenkonto_nr,
                tx.gegenkonto_blz,
                tx.vorgang,
                tx.verwendungszweck,
                tx.kundenreferenz,
                tx.waehrung,
                float(tx.betrag),
                tx.betrag_cent,
                float(tx.laufender_saldo) if tx.laufender_saldo is not None else None,
                tx.quelldatei,
                tx.vorkommen_in_dateien,
            ]
        )

    betrag_col = headers.index("betrag") + 1
    saldo_col = headers.index("laufender_saldo") + 1
    buch_col = headers.index("buchungstag") + 1
    val_col = headers.index("valuta") + 1
    for row_idx in range(2, len(result.transactions) + 2):
        ws.cell(row=row_idx, column=buch_col).number_format = "YYYY-MM-DD"
        if ws.cell(row=row_idx, column=val_col).value is not None:
            ws.cell(row=row_idx, column=val_col).number_format = "YYYY-MM-DD"
        ws.cell(row=row_idx, column=betrag_col).number_format = "#,##0.00"
        if ws.cell(row=row_idx, column=saldo_col).value is not None:
            ws.cell(row=row_idx, column=saldo_col).number_format = "#,##0.00"

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(result.transactions) + 1}"
    width_overrides = {
        "tx_id": 18,
        "konto_iban": 24,
        "buchungstag": 13,
        "valuta": 13,
        "valuta_raw": 13,
        "auftraggeber": 20,
        "empfaenger": 32,
        "gegenkonto_iban": 24,
        "vorgang": 20,
        "verwendungszweck": 55,
        "betrag": 14,
        "laufender_saldo": 16,
        "quelldatei": 44,
    }
    for idx, name in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width_overrides.get(name, 15)

    # Second sheet: segments & gaps
    ws_rep = wb.create_sheet("Segmente_und_Luecken")
    ws_rep.append(["Segmente"])
    ws_rep["A1"].font = Font(bold=True)
    ws_rep.append(
        [
            "konto_iban",
            "segment_id",
            "start_datum",
            "end_datum",
            "anfangssaldo",
            "umsatz_summe",
            "endsaldo",
            "saldo_stimmt",
            "transaktionen_anzahl",
            "dateien",
        ]
    )
    for seg in result.segments:
        ws_rep.append(
            [
                seg.konto_iban,
                seg.segment_id,
                seg.start_datum,
                seg.end_datum,
                float(seg.anfangssaldo),
                float(seg.umsatz_summe),
                float(seg.endsaldo),
                seg.saldo_stimmt,
                seg.transaktionen_anzahl,
                ", ".join(seg.dateien),
            ]
        )

    ws_rep.append([])
    ws_rep.append(["Erkannte Export-Lücken"])
    ws_rep.cell(row=ws_rep.max_row, column=1).font = Font(bold=True)
    ws_rep.append(
        [
            "konto_iban",
            "nach_datei",
            "bis_datum",
            "saldo_vor_luecke",
            "vor_datei",
            "ab_datum",
            "saldo_nach_luecke",
            "fehlender_nettoumsatz",
        ]
    )
    for gap in result.gaps:
        ws_rep.append(
            [
                gap.konto_iban,
                gap.nach_datei,
                gap.bis_datum,
                float(gap.saldo_vor_luecke),
                gap.vor_datei,
                gap.ab_datum,
                float(gap.saldo_nach_luecke),
                float(gap.fehlender_nettoumsatz),
            ]
        )

    wb.save(xlsx_path)
