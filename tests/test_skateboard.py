"""Unit tests for src/skateboard.py (Step 1: list booking partners)."""

from __future__ import annotations

import csv
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from src.skateboard import collect_partners, main as skateboard_main


class SkateboardTests(unittest.TestCase):
    def test_collect_partners_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "sample_transactions.csv"
            with csv_path.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(
                    ["buchungstag", "konto_name", "auftraggeber", "empfaenger", "betrag"]
                )
                writer.writerow(["2024-01-10", "Max", "Max", "Baecker Mueller", "-12.50"])
                writer.writerow(["2024-02-10", "Max", "Max", "Baecker Mueller", "-7.50"])
                writer.writerow(["2024-03-01", "Max", "Max", "Arbeitgeber", "2500.00"])
                writer.writerow(["2023-12-01", "Max", "Max", "Alt-Partner", "-50.00"])

            partners = collect_partners([csv_path], jahr=2024)
            self.assertEqual(
                partners,
                [
                    ("Arbeitgeber", 1, Decimal("2500.00")),
                    ("Baecker Mueller", 2, Decimal("-20.00")),
                ],
            )

            out_csv = root / "partners.csv"
            self.assertEqual(
                skateboard_main(
                    [
                        "--input", str(root),
                        "--jahr", "2024",
                        "--nur-ausgaben",
                        "--export", str(out_csv),
                    ]
                ),
                0,
            )
            with out_csv.open("r", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["partner"], "Baecker Mueller")
            self.assertEqual(rows[0]["summe_eur"], "-20.00")

            unique_txt = root / "unique_partners.txt"
            self.assertEqual(
                skateboard_main(
                    [
                        "--input", str(root),
                        "--jahr", "2024",
                        "--unique",
                        "--export", str(unique_txt),
                    ]
                ),
                0,
            )
            self.assertEqual(
                unique_txt.read_text(encoding="utf-8").splitlines(),
                ["Arbeitgeber", "Baecker Mueller"],
            )

            tx_csv = root / "partner_tx.csv"
            self.assertEqual(
                skateboard_main(
                    [
                        "--input", str(root),
                        "--partner", "mueller",
                        "--export", str(tx_csv),
                    ]
                ),
                0,
            )
            with tx_csv.open("r", encoding="utf-8") as fh:
                tx_rows = list(csv.DictReader(fh))
            self.assertEqual(len(tx_rows), 2)


if __name__ == "__main__":
    unittest.main()
