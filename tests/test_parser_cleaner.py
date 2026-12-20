"""Unit tests for VR-Bank CSV parser and deduplicating cleaner."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from src.cleaner import clean_directory, export_cleaning_result
from src.parser import parse_csv_file, unwrap_fiducia_verwendungszweck


LEGACY_TEMPLATE = """"Raiffeisenbank Beispiel eG"

"Umsatzanzeige"

"BLZ:";"77365792";;"Datum:";"21.11.2020"
"Konto:";"9999999";;"Uhrzeit:";"10:00:00"
"Abfrage von:";"Max Muster";;"Kontoinhaber:";"Erika Muster"

"Zeitraum:";"Alle Umsätze";"von:";;"bis:";
"Betrag in EUR:";;"von:";" ";"bis:";" "
"Sortiert nach:";"Buchungstag";"absteigend"

"Buchungstag";"Valuta";"Auftraggeber/Zahlungsempfänger";"Empfänger/Zahlungspflichtiger";"Konto-Nr.";"IBAN";"BLZ";"BIC";"Vorgang/Verwendungszweck";"Kundenreferenz";"Währung";"Umsatz";" "
{rows}
"""


class ParserAndCleanerTests(unittest.TestCase):
    def test_unwrap_fiducia_verwendungszweck_rejoins_27char_wraps(self) -> None:
        raw = (
            "UEBERWEISUNG\n"
            "VL0017118 / VR0017525 TAN:A\n"
            "uftrag nicht TAN-pflichtig,\n"
            "da Kleinbetragszahlung IBA\n"
            "N: DE18502109000216071018 B\n"
            "IC: CITIDEFFXXX"
        )
        vorgang, text = unwrap_fiducia_verwendungszweck(raw)
        self.assertEqual(vorgang, "UEBERWEISUNG")
        self.assertIn("TAN:Auftrag nicht TAN-pflichtig,da Kleinbetragszahlung", text)
        self.assertIn("IBAN: DE18502109000216071018", text)
        self.assertIn("BIC: CITIDEFFXXX", text)

    def test_legacy_parsing_sh_sign_non_calendar_valuta_and_balance(self) -> None:
        rows = "\n".join(
            [
                '"01.03.2021";"30.02.2021";"";"";"";"";"";"";"ABSCHLUSS\n\nABSCHLUSS PER 28.02.2021";"";"EUR";"5,00";"S"',
                '"15.02.2021";"15.02.2021";"Erika Muster";"Arbeitgeber GmbH";"";"DE11111111111111111111";"";"GENODEFF";"GUTSCHRIFT\nRente";"";"EUR";"1.234,56";"H"',
                '"15.02.2021";;;;;;;;;"Anfangssaldo";"EUR";"1.000,00";"H"',
                '"01.03.2021";;;;;;;;;"Endsaldo";"EUR";"2.229,56";"H"',
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Umsaetze_DE04773657920009999999_2021.03.05.csv"
            p.write_text(LEGACY_TEMPLATE.format(rows=rows), encoding="cp1252")

            parsed = parse_csv_file(p)
            self.assertEqual(parsed.format_name, "vr_legacy_fiducia")
            self.assertEqual(parsed.encoding, "cp1252")
            self.assertEqual(parsed.konto_iban, "DE04773657920009999999")
            self.assertEqual(len(parsed.transactions), 2)
            self.assertTrue(parsed.balance_matches)
            self.assertEqual(parsed.transactions[0].betrag, Decimal("-5.00"))
            self.assertIsNone(parsed.transactions[0].valuta)
            self.assertEqual(parsed.transactions[0].valuta_raw, "30.02.2021")
            self.assertEqual(parsed.transactions[1].betrag, Decimal("1234.56"))
            self.assertEqual(parsed.transactions[1].valuta, date(2021, 2, 15))

    def test_dedup_preserves_genuine_same_day_duplicates_and_detects_gap(self) -> None:
        # File 1: two identical 10.00 EUR withdrawals on the same day + overlap
        rows1 = "\n".join(
            [
                '"10.01.2021";"10.01.2021";"Erika Muster";"Bankautomat";"";"";"";"";"GAA-AUSZAHLUNG\nAuszahlung";"";"EUR";"10,00";"S"',
                '"10.01.2021";"10.01.2021";"Erika Muster";"Bankautomat";"";"";"";"";"GAA-AUSZAHLUNG\nAuszahlung";"";"EUR";"10,00";"S"',
                '"10.01.2021";;;;;;;;;"Anfangssaldo";"EUR";"500,00";"H"',
                '"10.01.2021";;;;;;;;;"Endsaldo";"EUR";"480,00";"H"',
            ]
        )
        # File 2 overlaps File 1 and adds one transaction on 12.01.2021
        rows2 = "\n".join(
            [
                '"12.01.2021";"12.01.2021";"Erika Muster";"Baecker";"";"DE22222222222222222222";"";"BYLADEM1";"BASISLASTSCHRIFT\nBrot";"";"EUR";"5,50";"S"',
                '"10.01.2021";"10.01.2021";"Erika Muster";"Bankautomat";"";"";"";"";"GAA-AUSZAHLUNG\nAuszahlung";"";"EUR";"10,00";"S"',
                '"10.01.2021";"10.01.2021";"Erika Muster";"Bankautomat";"";"";"";"";"GAA-AUSZAHLUNG\nAuszahlung";"";"EUR";"10,00";"S"',
                '"10.01.2021";;;;;;;;;"Anfangssaldo";"EUR";"500,00";"H"',
                '"12.01.2021";;;;;;;;;"Endsaldo";"EUR";"474,50";"H"',
            ]
        )
        # File 3 starts after a gap (474.50 -> 400.00 missing -74.50)
        rows3 = "\n".join(
            [
                '"01.02.2021";"01.02.2021";"Erika Muster";"Apotheke";"";"DE33333333333333333333";"";"BYLADEM1";"BASISLASTSCHRIFT\nRezept";"";"EUR";"20,00";"S"',
                '"01.02.2021";;;;;;;;;"Anfangssaldo";"EUR";"400,00";"H"',
                '"01.02.2021";;;;;;;;;"Endsaldo";"EUR";"380,00";"H"',
            ]
        )

        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp) / "raw"
            out_dir = Path(tmp) / "processed"
            raw_dir.mkdir()
            (raw_dir / "Umsaetze_DE04773657920009999999_2021.01.10.csv").write_text(
                LEGACY_TEMPLATE.format(rows=rows1), encoding="cp1252"
            )
            (raw_dir / "Umsaetze_DE04773657920009999999_2021.01.15.csv").write_text(
                LEGACY_TEMPLATE.format(rows=rows2), encoding="cp1252"
            )
            (raw_dir / "Umsaetze_DE04773657920009999999_2021.02.05.csv").write_text(
                LEGACY_TEMPLATE.format(rows=rows3), encoding="cp1252"
            )

            res = clean_directory(raw_dir)
            self.assertEqual(res.raw_tx_count, 6)
            self.assertEqual(res.deduped_tx_count, 4)
            self.assertEqual(res.duplicate_rows_removed, 2)
            self.assertEqual(len(res.segments), 2)
            self.assertTrue(all(s.saldo_stimmt for s in res.segments))
            self.assertEqual(len(res.gaps), 1)
            self.assertEqual(res.gaps[0].fehlender_nettoumsatz, Decimal("-74.50"))

            written = export_cleaning_result(res, out_dir, "test")
            self.assertTrue(written["csv"].exists())
            self.assertTrue(written["gaps"].exists())
            self.assertTrue(written["xlsx"].exists())
            self.assertTrue(written["report"].exists())

            with written["gaps"].open("r", encoding="utf-8") as fh:
                gap_rows = list(csv.DictReader(fh))
            self.assertEqual(len(gap_rows), 1)
            self.assertEqual(gap_rows[0]["luecke_id"], "1")
            self.assertEqual(gap_rows[0]["fehlender_nettoumsatz"], "-74.50")
            self.assertEqual(gap_rows[0]["fehlender_nettoumsatz_cent"], "-7450")

            with written["csv"].open("r", encoding="utf-8") as fh:
                csv_rows = list(csv.DictReader(fh))
            self.assertEqual(len(csv_rows), 4)
            self.assertEqual(csv_rows[0]["laufender_saldo"], "490.00")
            self.assertEqual(csv_rows[1]["laufender_saldo"], "480.00")
            self.assertEqual(csv_rows[2]["laufender_saldo"], "474.50")
            self.assertEqual(csv_rows[3]["laufender_saldo"], "380.00")

            report = json.loads(written["report"].read_text(encoding="utf-8"))
            self.assertEqual(report["zusammenfassung"]["luecken_anzahl"], 1)


if __name__ == "__main__":
    unittest.main()
