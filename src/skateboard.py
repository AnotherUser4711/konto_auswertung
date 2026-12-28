"""Skateboard MVP (Step 1): list all unique booking partners from *_transactions.csv."""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from src.tax_filter import discover_transaction_csvs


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


def collect_partners(
    csv_paths: list[Path],
    *,
    jahr: int | None = None,
    nur_ausgaben: bool = False,
) -> list[tuple[str, int, Decimal]]:
    """Return sorted (partner, count, net_amount) tuples across input CSVs."""
    year_prefix = f"{jahr}-" if jahr is not None else None
    grouped: dict[str, list[Decimal]] = defaultdict(list)

    for path in csv_paths:
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                datum = (row.get("buchungstag") or "").strip()
                if year_prefix and not datum.startswith(year_prefix):
                    continue
                betrag = Decimal((row.get("betrag") or "0").strip())
                if nur_ausgaben and betrag >= Decimal("0"):
                    continue
                partner = _extract_partner(row)
                grouped[partner].append(betrag)

    result = [
        (partner, len(amounts), sum(amounts, Decimal("0.00")))
        for partner, amounts in grouped.items()
    ]
    result.sort(key=lambda item: item[0].casefold())
    return result


def find_partner_transactions(
    csv_paths: list[Path],
    needle: str,
    *,
    jahr: int | None = None,
    nur_ausgaben: bool = False,
) -> list[dict[str, str]]:
    """Return all transactions where needle appears in empfaenger or auftraggeber."""
    year_prefix = f"{jahr}-" if jahr is not None else None
    needle_lower = needle.strip().casefold()
    matches: list[dict[str, str]] = []

    for path in csv_paths:
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                datum = (row.get("buchungstag") or "").strip()
                if year_prefix and not datum.startswith(year_prefix):
                    continue
                betrag = Decimal((row.get("betrag") or "0").strip())
                if nur_ausgaben and betrag >= Decimal("0"):
                    continue
                empfaenger = row.get("empfaenger") or ""
                auftraggeber = row.get("auftraggeber") or ""
                if needle_lower in empfaenger.casefold() or needle_lower in auftraggeber.casefold():
                    matches.append(row)

    matches.sort(key=lambda r: (r.get("buchungstag", ""), r.get("tx_id", "")))
    return matches


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Skateboard Step 1: list all booking partners in *_transactions.csv."
    )
    parser.add_argument(
        "--input",
        required=True,
        nargs="+",
        type=Path,
        help="One or more *_transactions.csv files or directories containing them.",
    )
    parser.add_argument("--jahr", type=int, default=None, help="Optional year filter (e.g. 2024).")
    parser.add_argument(
        "--nur-ausgaben",
        action="store_true",
        help="Only include outgoing transactions (betrag < 0).",
    )
    parser.add_argument(
        "--sort",
        choices=["name", "anzahl", "summe"],
        default="name",
        help="Sort order (default: name).",
    )
    parser.add_argument(
        "--unique",
        action="store_true",
        help="Print only unique partner names (no counts or amounts).",
    )
    parser.add_argument(
        "--partner",
        default=None,
        help="Case-insensitive substring search in empfaenger/auftraggeber; prints matching transactions.",
    )
    parser.add_argument(
        "--export",
        type=Path,
        default=None,
        help="Optional CSV output path for the partner list.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    csv_paths = discover_transaction_csvs(args.input)

    if args.partner:
        matches = find_partner_transactions(
            csv_paths,
            args.partner,
            jahr=args.jahr,
            nur_ausgaben=args.nur_ausgaben,
        )
        total = Decimal("0.00")
        print(f"{'Datum':<10}  {'Betrag':>10}  {'Auftraggeber':<22}  {'Empfänger':<24}  {'Verwendungszweck'}")
        print("-" * 105)
        for row in matches:
            betrag = Decimal((row.get("betrag") or "0").strip())
            total += betrag
            ag = " ".join((row.get("auftraggeber") or "").split())[:22]
            empf = " ".join((row.get("empfaenger") or "").split())[:24]
            zweck = " ".join((row.get("verwendungszweck") or row.get("vorgang") or "").split())[:35]
            print(f"{row.get('buchungstag', ''):<10}  {betrag:>10.2f}  {ag:<22}  {empf:<24}  {zweck}")
        print("-" * 105)
        print(f"Treffer: {len(matches)} | Summe: {total:.2f} EUR")
        if args.export is not None and matches:
            args.export.parent.mkdir(parents=True, exist_ok=True)
            fieldnames = list(matches[0].keys())
            with args.export.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(matches)
            print(f"Exportiert nach: {args.export}")
        return 0

    partners = collect_partners(csv_paths, jahr=args.jahr, nur_ausgaben=args.nur_ausgaben)

    if args.sort == "anzahl":
        partners.sort(key=lambda item: (-item[1], item[0].casefold()))
    elif args.sort == "summe":
        partners.sort(key=lambda item: (item[2], item[0].casefold()))

    if args.unique:
        for partner, _, _ in partners:
            print(partner)
        if args.export is not None:
            args.export.parent.mkdir(parents=True, exist_ok=True)
            args.export.write_text(
                "\n".join(partner for partner, _, _ in partners) + ("\n" if partners else ""),
                encoding="utf-8",
            )
        return 0

    print(f"{'Partner':<45}  {'Anz':>5}  {'Summe (EUR)':>12}")
    print("-" * 68)
    for partner, count, total in partners:
        label = partner if len(partner) <= 45 else partner[:44] + "…"
        print(f"{label:<45}  {count:>5}  {total:>12.2f}")
    print("-" * 68)
    print(f"Eindeutige Buchungspartner: {len(partners)}")

    if args.export is not None:
        args.export.parent.mkdir(parents=True, exist_ok=True)
        with args.export.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["partner", "anzahl", "summe_eur"])
            for partner, count, total in partners:
                writer.writerow([partner, count, f"{total:.2f}"])
        print(f"Exportiert nach: {args.export}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
