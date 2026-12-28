"""Unit tests for the rule-based tax filter."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from src.tax_filter import main as tax_main


class TaxFilterTests(unittest.TestCase):
    def test_tax_filter_matches_rules_filters_year_and_collects_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            in_dir = root / "processed"
            out_dir = root / "out"
            in_dir.mkdir()

            csv_file = in_dir / "konto_DE11_transactions.csv"
            with csv_file.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(
                    [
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
                )
                writer.writerow(
                    [
                        "tx1",
                        "DE11",
                        "Giro",
                        "1",
                        "2024-03-10",
                        "2024-03-10",
                        "10.03.2024",
                        "Max",
                        "Mueller Heizung GmbH",
                        "DE99",
                        "",
                        "",
                        "",
                        "UEBERWEISUNG",
                        "Wartung Heizungsanlage",
                        "",
                        "EUR",
                        "-250.00",
                        "-25000",
                        "1000.00",
                        "src1.csv",
                        "1",
                    ]
                )
                writer.writerow(
                    [
                        "tx2",
                        "DE11",
                        "Giro",
                        "1",
                        "2024-04-01",
                        "2024-04-01",
                        "01.04.2024",
                        "Max",
                        "Eigenes Sparkonto",
                        "DE88",
                        "",
                        "",
                        "",
                        "UEBERWEISUNG",
                        "Umbuchung Heizung Ruecklage",
                        "",
                        "EUR",
                        "-500.00",
                        "-50000",
                        "500.00",
                        "src1.csv",
                        "1",
                    ]
                )
                writer.writerow(
                    [
                        "tx3",
                        "DE11",
                        "Giro",
                        "1",
                        "2024-05-15",
                        "2024-05-15",
                        "15.05.2024",
                        "Max",
                        "Unbekannter Verein",
                        "DE77",
                        "",
                        "",
                        "",
                        "LASTSCHRIFT",
                        "Rechnung 4711",
                        "",
                        "EUR",
                        "-150.00",
                        "-15000",
                        "350.00",
                        "src1.csv",
                        "1",
                    ]
                )
                writer.writerow(
                    [
                        "tx4",
                        "DE11",
                        "Giro",
                        "1",
                        "2023-12-20",
                        "2023-12-20",
                        "20.12.2023",
                        "Max",
                        "Alte Apotheke",
                        "DE66",
                        "",
                        "",
                        "",
                        "LASTSCHRIFT",
                        "Medikamente",
                        "",
                        "EUR",
                        "-40.00",
                        "-4000",
                        "1250.00",
                        "src0.csv",
                        "1",
                    ]
                )

            exit_code = tax_main(
                [
                    "--input",
                    str(in_dir),
                    "--rules",
                    "/home/install/dev/konto_auswertung/config/steuer_regeln.yaml",
                    "--jahr",
                    "2024",
                    "--output-dir",
                    str(out_dir),
                ]
            )
            self.assertEqual(exit_code, 0)

            out_csv = out_dir / "steuer_2024.csv"
            out_xlsx = out_dir / "steuer_2024.xlsx"
            out_report = out_dir / "steuer_2024_report.json"
            self.assertTrue(out_csv.exists())
            self.assertTrue(out_xlsx.exists())
            self.assertTrue(out_report.exists())

            with out_csv.open("r", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["tx_id"], "tx1")
            self.assertEqual(rows[0]["steuer_kategorie"], "Handwerkerleistungen (§ 35a)")

            report = json.loads(out_report.read_text(encoding="utf-8"))
            self.assertEqual(report["gepruefte_buchungen"], 3)
            self.assertEqual(report["treffer_anzahl"], 1)
            self.assertEqual(report["pruefkandidaten_anzahl"], 1)

            wb = load_workbook(out_xlsx)
            self.assertEqual(
                wb.sheetnames,
                ["Zusammenfassung", "Steuer_Buchungen", "Grosse_Ausgaben_Pruefen"],
            )
            self.assertEqual(wb["Grosse_Ausgaben_Pruefen"]["A2"].value, "tx3")


if __name__ == "__main__":
    unittest.main()
