"""CLI entrypoint for inspecting and cleaning bank CSV folders."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.cleaner import (
    clean_directory,
    export_cleaning_result,
    split_cleaning_result_by_account,
)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Parse, deduplicate, and verify VR-Bank CSV exports."
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Input directory containing raw bank CSV files.",
    )
    parser.add_argument(
        "--output-dir",
        default=Path("data/processed"),
        type=Path,
        help="Output directory for cleaned files (default: data/processed).",
    )
    parser.add_argument(
        "--prefix",
        default=None,
        help="Output filename prefix (default: name of input directory).",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--split-by-account",
        action="store_true",
        help="Write separate output files per IBAN even if only one account is present.",
    )
    mode_group.add_argument(
        "--combine",
        action="store_true",
        help="Write one combined output set even if multiple accounts are present.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    input_dir: Path = args.input
    if not input_dir.is_dir():
        raise SystemExit(f"Input directory not found or not accessible: {input_dir}")

    prefix = args.prefix or input_dir.name
    result = clean_directory(input_dir)
    per_account = split_cleaning_result_by_account(result)
    should_split = args.split_by_account or (len(per_account) > 1 and not args.combine)

    if should_split and per_account:
        written: dict[str, Path] = {}
        for iban, acc_result in per_account.items():
            acc_written = export_cleaning_result(acc_result, args.output_dir, f"{prefix}_{iban}")
            for kind, path in acc_written.items():
                written[f"{iban}.{kind}"] = path
    else:
        written = export_cleaning_result(result, args.output_dir, prefix)

    print(f"Input directory: {input_dir}")
    print(f"Files processed: {len(result.file_summaries)}")
    print(f"Raw transactions: {result.raw_tx_count}")
    print(f"Unique transactions: {result.deduped_tx_count} (removed {result.duplicate_rows_removed} duplicates)")
    for seg in result.segments:
        print(
            f"  Segment {seg.segment_id} ({seg.start_datum} .. {seg.end_datum}): "
            f"tx={seg.transaktionen_anzahl}, start={seg.anfangssaldo:.2f}, "
            f"sum={seg.umsatz_summe:.2f}, end={seg.endsaldo:.2f}, match={seg.saldo_stimmt}"
        )
    for gap in result.gaps:
        print(
            f"  GAP {gap.bis_datum} -> {gap.ab_datum}: "
            f"missing net={gap.fehlender_nettoumsatz:.2f} EUR "
            f"({gap.nach_datei} -> {gap.vor_datei})"
        )
    for kind, path in written.items():
        print(f"  Wrote {kind}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
