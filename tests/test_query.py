"""Unit tests for src/query.py."""

from __future__ import annotations

import csv
import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path

from src.query import (
    QueryFilter,
    export_transactions,
    filter_transactions,
    group_transactions,
    load_transactions,
    main as query_main,
)

HAS_OPENPYXL = importlib.util.find_spec("openpyxl") is not None


def _write_sample_transactions(path: Path) -> None:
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
    rows = [
        [
            "t1", "DE11", "Giro", "1", "2024-03-05", "2024-03-05", "05.03.2024",
            "Giro", "REWE Markt", "DE91", "", "", "", "KARTENZAHLUNG",
            "Einkauf Lebensmittel", "", "EUR", "-45.50", "-4550", "954.50", "a.csv", "1",
        ],
        [
            "t2", "DE11", "Giro", "1", "2024-03-10", "2024-03-10", "10.03.2024",
            "Giro", "REWE Getraenke", "DE91", "", "", "", "KARTENZAHLUNG",
            "Getraenke Kiste", "", "EUR", "-20.00", "-2000", "934.50", "a.csv", "1",
        ],
        [
            "t3", "DE11", "Giro", "1", "2024-03-15", "2024-03-15", "15.03.2024",
            "Giro", "Arbeitgeber GmbH", "DE92", "", "", "", "GUTSCHRIFT",
            "Gehalt Maerz", "", "EUR", "2500.00", "250000", "3434.50", "a.csv", "1",
        ],
        [
            "t4", "DE11", "Giro", "1", "2024-04-01", "2024-04-01", "01.04.2024",
            "Giro", "Tagesgeld", "DE22", "", "", "", "UEBERWEISUNG",
            "Sparrate April", "", "EUR", "-500.00", "-50000", "2934.50", "a.csv", "1",
        ],
        [
            "t5", "DE22", "Tagesgeld", "1", "2024-04-01", "2024-04-01", "01.04.2024",
            "Tagesgeld", "Giro", "DE11", "", "", "", "GUTSCHRIFT",
            "Umbuchung vom Giro", "", "EUR", "500.00", "50000", "1500.00", "b.csv", "1",
        ],
        [
            "t6", "DE11", "Giro", "1", "2023-11-20", "2023-11-20", "20.11.2023",
            "Giro", "Stadtwerke", "DE93", "", "", "", "LASTSCHRIFT",
            "Strom Abschlag", "", "EUR", "-120.00", "-12000", "1000.00", "old.csv", "1",
        ],
    ]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        writer.writerows(rows)


class QueryTests(unittest.TestCase):
    def test_filters_date_text_exclude_amount_and_transfers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "konto_transactions.csv"
            _write_sample_transactions(csv_path)
            txs = load_transactions([csv_path])

            # Month + search OR + exclude
            res = filter_transactions(
                txs,
                QueryFilter(monat="2024-03", suche=("rewe",), ohne=("getraenke",)),
            )
            self.assertEqual([t.tx_id for t in res], ["t1"])

            # Search AND
            res_and = filter_transactions(
                txs,
                QueryFilter(suche=("rewe", "lebensmittel"), suche_und=True),
            )
            self.assertEqual([t.tx_id for t in res_and], ["t1"])

            # Exclude internal transfers (own IBAN DE22/DE11 + keyword Umbuchung)
            res_no_transfers = filter_transactions(
                txs,
                QueryFilter(jahr=2024, ohne_umbuchungen=True),
            )
            self.assertEqual([t.tx_id for t in res_no_transfers], ["t1", "t2", "t3"])

            # min-abs + nur_ausgaben + von/bis
            res_big = filter_transactions(
                txs,
                QueryFilter(
                    von="2023-01-01",
                    bis="2024-03-31",
                    nur_ausgaben=True,
                    min_abs=Decimal("100"),
                ),
            )
            self.assertEqual([t.tx_id for t in res_big], ["t6"])

            # Account filter
            res_konto = filter_transactions(txs, QueryFilter(konto="DE22"))
            self.assertEqual([t.tx_id for t in res_konto], ["t5"])

            # Income filter
            res_inc = filter_transactions(
                txs,
                QueryFilter(jahr=2024, nur_einnahmen=True, ohne_umbuchungen=True),
            )
            self.assertEqual([t.tx_id for t in res_inc], ["t3"])

    def test_grouping_and_cli_csv_exports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "konto_transactions.csv"
            _write_sample_transactions(csv_path)

            txs = load_transactions([csv_path])
            txs_2024 = filter_transactions(
                txs,
                QueryFilter(jahr=2024, ohne_umbuchungen=True),
            )
            by_month = group_transactions(txs_2024, "monat")
            self.assertEqual(len(by_month), 1)
            self.assertEqual(by_month[0].gruppe, "2024-03")
            self.assertEqual(by_month[0].anzahl, 3)
            self.assertEqual(by_month[0].einnahmen, Decimal("2500.00"))
            self.assertEqual(by_month[0].ausgaben, Decimal("-65.50"))
            self.assertEqual(by_month[0].netto, Decimal("2434.50"))

            by_vorgang = group_transactions(txs_2024, "vorgang", sort_by="anzahl")
            self.assertEqual(by_vorgang[0].gruppe, "KARTENZAHLUNG")
            self.assertEqual(by_vorgang[0].anzahl, 2)

            # CLI: grouped export to CSV with limit
            out_group_csv = root / "out" / "partner_summary.csv"
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = query_main(
                    [
                        "--input", str(root),
                        "--jahr", "2024",
                        "--ohne-umbuchungen",
                        "--group-by", "partner",
                        "--sort", "betrag",
                        "--limit", "2",
                        "--export", str(out_group_csv),
                    ]
                )
            self.assertEqual(code, 0)
            self.assertIn("Treffer: 3", buf.getvalue())
            with out_group_csv.open("r", encoding="utf-8") as fh:
                grows = list(csv.DictReader(fh))
            self.assertEqual(len(grows), 2)
            self.assertEqual(grows[0]["partner"], "REWE Markt")
            self.assertEqual(grows[0]["netto"], "-45.50")

            # CLI: detail export to CSV with regex and betrag-min/max
            out_csv = root / "out" / "details.csv"
            with redirect_stdout(io.StringIO()):
                code = query_main(
                    [
                        "--input", str(csv_path),
                        "--regex", r"rewe|strom",
                        "--betrag-min", "-150",
                        "--betrag-max", "-30",
                        "--sort", "betrag-abs",
                        "--export", str(out_csv),
                    ]
                )
            self.assertEqual(code, 0)
            with out_csv.open("r", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([r["tx_id"] for r in rows], ["t6", "t1"])

            # Unsupported export suffix raises ValueError
            with self.assertRaises(ValueError):
                export_transactions(txs_2024, root / "out" / "bad.json")

    @unittest.skipUnless(HAS_OPENPYXL, "openpyxl not installed in current interpreter")
    def test_cli_xlsx_export(self) -> None:
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "konto_transactions.csv"
            _write_sample_transactions(csv_path)

            out_xlsx = root / "out" / "partner_summary.xlsx"
            with redirect_stdout(io.StringIO()):
                code = query_main(
                    [
                        "--input", str(root),
                        "--jahr", "2024",
                        "--ohne-umbuchungen",
                        "--group-by", "partner",
                        "--sort", "betrag",
                        "--limit", "2",
                        "--export", str(out_xlsx),
                    ]
                )
            self.assertEqual(code, 0)
            wb = load_workbook(out_xlsx)
            ws = wb.active
            self.assertEqual(ws.max_row, 3)
            self.assertEqual(ws["A2"].value, "REWE Markt")

            detail_xlsx = root / "out" / "details.xlsx"
            with redirect_stdout(io.StringIO()):
                code = query_main(
                    [
                        "--input", str(csv_path),
                        "--jahr", "2024",
                        "--ohne-umbuchungen",
                        "--export", str(detail_xlsx),
                    ]
                )
            self.assertEqual(code, 0)
            wb_det = load_workbook(detail_xlsx)
            self.assertEqual(wb_det.active.max_row, 4)

    def test_manual_bargeld_csv_compatibility(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bargeld = root / "bargeld.csv"
            with bargeld.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(
                    [
                        "buchungstag",
                        "empfaenger",
                        "betrag",
                        "verwendungszweck",
                        "kategorie",
                        "konto_name",
                        "waehrung",
                    ]
                )
                writer.writerow(
                    ["2024-05-02", "Baecker", "-6.40", "Broetchen", "Lebensmittel", "Bargeld", "EUR"]
                )

            txs = load_transactions([bargeld])
            self.assertEqual(len(txs), 1)
            self.assertEqual(txs[0].partner, "Baecker")
            self.assertEqual(txs[0].konto_name, "Bargeld")
            self.assertEqual(txs[0].betrag, Decimal("-6.40"))

            matched = filter_transactions(txs, QueryFilter(suche=("lebensmittel",)))
            self.assertEqual(len(matched), 1)


if __name__ == "__main__":
    unittest.main()
