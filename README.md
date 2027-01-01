# Konto-Auswertung (VR-Bank CSV) – Benutzungshinweise

Dieses Werkzeug liest exportierte VR-Bank-Kontoauszüge (CSV-Dateien im alten Fiducia- sowie im neueren Atruvia-Format) **rein lesend** ein, dedupliziert überlappende Exporte, prüft die Salden centgenau je zusammenhängendem Segment, erkennt fehlende Zeiträume (Lücken) und exportiert bereinigte Dateien für Excel/LibreOffice, Actual Budget oder die weitere Auswertung.

---

## 1. Aufruf im Terminal

Führen Sie die Anwendung aus dem Projektverzeichnis aus:

```bash
cd /home/install/dev/konto_auswertung
python3 -m src.cli --input <EINGABEORDNER> [--output-dir <AUSGABEORDNER>] [--prefix <NAME>]
```

---

## 2. Alle CLI-Optionen

| Option | Pflicht? | Standardwert | Beschreibung |
|---|---|---|---|
| `--input <ORDNER>` | **Ja** | – | Eingabeordner mit den rohen VR-Bank-CSV-Dateien (`*.csv`). Die Quelldateien werden **nur gelesen**, niemals verändert. |
| `--output-dir <ORDNER>` | Nein | `data/processed` | Ausgabeverzeichnis (frei wählbar; wird automatisch erstellt, falls nicht vorhanden). |
| `--prefix <NAME>` | Nein | Name des `--input`-Ordners | Präfix für die erzeugten Dateinamen. |
| `--split-by-account` | Nein | Automatisch ab 2 Konten | Erzwingt auch bei nur einem Konto getrennte Dateinamen mit IBAN (`<prefix>_<IBAN>_...`). |
| `--combine` | Nein | Aus | Schreibt auch bei mehreren Konten im Ordner eine einzige gemeinsame Ausgabedatei statt pro Konto. |
| `--help` / `-h` | Nein | – | Zeigt die Hilfe im Terminal an. |

---

## 3. Verhalten bei einem oder mehreren Konten

- **1 Konto im Eingabeordner:**  
  Es wird ein Dateisatz erzeugt:
  - `<prefix>_transactions.csv`
  - `<prefix>_luecken.csv`
  - `<prefix>_transactions.xlsx`
  - `<prefix>_report.json`

- **Mehrere Konten im Eingabeordner (Standardverhalten):**  
  Alle CSV-Dateien werden automatisch nach `konto_iban` gruppiert. Deduplizierung, Saldenprüfung und Lückenerkennung laufen **für jedes Konto getrennt**, und pro Konto wird eine eigene konsolidierte Ausgabe erzeugt:
  - `<prefix>_<IBAN>_transactions.csv`
  - `<prefix>_<IBAN>_luecken.csv`
  - `<prefix>_<IBAN>_transactions.xlsx`
  - `<prefix>_<IBAN>_report.json`

*(Mit `--combine` lässt sich dieses automatische Aufteilen bei Bedarf abschalten.)*

---

## 4. Beschreibung der Ausgabedateien

1. **`*_transactions.csv`:** Bereinigte, chronologisch sortierte Buchungen (UTF-8, Komma-getrennt, ISO-Datum `YYYY-MM-DD`, Betrag mit Punkt sowie `betrag_cent` und `laufender_saldo`). Gut geeignet für den Import in **Actual Budget**.
2. **`*_luecken.csv`:** Separate Übersicht aller erkannten Saldenlücken zwischen zwei Exportdateien (`luecke_id`, `konto_iban`, `nach_datei`, `bis_datum`, `saldo_vor_luecke`, `vor_datei`, `ab_datum`, `saldo_nach_luecke`, `fehlender_nettoumsatz`, `fehlender_nettoumsatz_cent`).
3. **`*_transactions.xlsx`:** Excel-/LibreOffice-Arbeitsmappe mit zwei Tabellenblättern (`Transaktionen` und `Segmente_und_Luecken`).
4. **`*_report.json`:** Maschinenlesbarer Prüfbericht mit Zusammenfassung, Dateiliste, Segmenten, Lücken und Warnungen.

---

## 5. Praxisbeispiele

```bash
# Beispiel 1: Einzelkonto, Standard-Ausgabe nach data/processed/elfriede_*
python3 -m src.cli --input /mnt/synology/Erwin/de.h19.csv.parser.bank/csv/elfriede

# Beispiel 2: Ordner mit mehreren Konten und eigenem Ausgabeverzeichnis
python3 -m src.cli \
  --input /mnt/synology/Erwin/csv-export \
  --output-dir data/processed/eh \
  --prefix eh

# Beispiel 3: Mehrere Konten explizit in eine gemeinsame Datei schreiben
python3 -m src.cli \
  --input /mnt/synology/Erwin/csv-export \
  --output-dir data/processed/gesamt \
  --combine
```

---

## 6. Datenschutz & Git-Schutz

Über `.gitignore` sind `data/` und `output/` ausgeschlossen. Persönliche Kontoauszüge, verarbeitete CSV/Excel-Dateien sowie manuelle Listen (z. B. `data/manual/bargeld.csv`) werden bei `git commit` / `git push` **nicht** ins Repository aufgenommen.

---

## 7. Steuer-Filter (konsolidierte CSVs durchsuchen)

Mit `src/tax_filter.py` und der Regeldatei `config/steuer_regeln.yaml` lassen sich konsolidierte `*_transactions.csv`-Dateien nach steuerlich relevanten Buchungen durchsuchen (z. B. Handwerker, haushaltsnahe Dienstleistungen, Spenden, Versicherungen, Gesundheitskosten):

```bash
cd /home/install/dev/konto_auswertung
python3 -m src.tax_filter --input data/processed/eh --jahr 2024
```

- `--input`: Eine oder mehrere `*_transactions.csv`-Dateien oder ein Ordner (durchsucht automatisch alle `*_transactions.csv`).
- `--jahr`: Optionales Steuerjahr (z. B. `2024`).
- `--rules`: Pfad zur Regeldatei (Standard: `config/steuer_regeln.yaml`).
- `--output-dir`: Ausgabeordner (Standard: `output/steuer`).

Erzeugt werden `steuer_<jahr>.xlsx` (Blätter `Zusammenfassung`, `Steuer_Buchungen`, `Grosse_Ausgaben_Pruefen`), `steuer_<jahr>.csv` und `steuer_<jahr>_report.json`.

---

## 8. Partner-Abfrage (`src.skateboard`)

Mit `src/skateboard.py` lassen sich alle eindeutigen Buchungspartner aus konsolidierten `*_transactions.csv`-Dateien auflisten oder gezielt Buchungen eines Partners durchsuchen (die Partner-Erkennung berücksichtigt automatisch sowohl das alte Fiducia- als auch das neue Atruvia-Format):

```bash
cd /home/install/dev/konto_auswertung

# Alle Buchungspartner 2024 sortiert nach Gesamtsumme anzeigen
python3 -m src.skateboard --input data/processed/eh --jahr 2024 --sort summe

# Nur eindeutige Partnernamen ausgeben und als Textliste speichern
python3 -m src.skateboard --input data/processed/eh --unique --export output/partner.txt

# Einzelbuchungen zu einem bestimmten Partner (Teilstring, case-insensitive) anzeigen
python3 -m src.skateboard --input data/processed/eh --partner "rewe" --nur-ausgaben
```

| Option | Pflicht? | Standardwert | Beschreibung |
|---|---|---|---|
| `--input <PFAD ...>` | **Ja** | – | Eine oder mehrere `*_transactions.csv`-Dateien oder Ordner (durchsucht automatisch alle `*_transactions.csv`). |
| `--jahr <YYYY>` | Nein | Alle Jahre | Filter auf ein Buchungsjahr (z. B. `2024`). |
| `--nur-ausgaben` | Nein | Aus | Berücksichtigt nur Ausgaben (`betrag < 0`). |
| `--sort {name,anzahl,summe}` | Nein | `name` | Sortierreihenfolge der Partner-Übersicht. |
| `--unique` | Nein | Aus | Gibt nur die eindeutigen Partnernamen ohne Anzahl/Summe aus. |
| `--partner <TEXT>` | Nein | – | Case-insensitive Teilstring-Suche in `empfaenger`/`auftraggeber`; gibt die passenden Einzelbuchungen inkl. Summe aus. |
| `--export <PFAD>` | Nein | – | Exportiert die Partnerliste (`.csv` bzw. Textliste bei `--unique`) oder die gefundenen Einzelbuchungen als CSV. |

---

## 9. Flexible Ad-hoc-Abfragen (`src.query`)

Mit `src/query.py` lassen sich konsolidierte `*_transactions.csv`-Dateien (sowie kompatible manuelle CSVs wie `data/manual/bargeld.csv`) flexibel filtern, gruppieren, sortieren und als `.csv` oder `.xlsx` exportieren:

```bash
cd /home/install/dev/konto_auswertung

# Monatsübersicht 2024 ohne interne Umbuchungen
python3 -m src.query --input data/processed/eh --jahr 2024 --ohne-umbuchungen --group-by monat

# Top-10-Partner nach Ausgabenhöhe im Jahr 2024 inkl. Excel-Export
python3 -m src.query --input data/processed/eh --jahr 2024 --nur-ausgaben \
  --ohne-umbuchungen --group-by partner --sort betrag --limit 10 \
  --export output/top10_partner_2024.xlsx

# Textsuche mit Ausschlussbegriff und Mindestbetrag
python3 -m src.query --input data/processed/eh --suche rewe edeka --ohne getraenke --min-abs 50

# Bankdaten und manuelle Bargeld-Datei gemeinsam abfragen
python3 -m src.query --input data/processed/eh data/manual/bargeld.csv --monat 2024-03
```

| Option | Beschreibung |
|---|---|
| `--input <PFAD ...>` *(Pflicht)* | Eine oder mehrere `*_transactions.csv`-Dateien (oder kompatible CSVs) bzw. Ordner. |
| `--jahr <YYYY>` / `--monat <YYYY-MM>` | Filter nach Buchungsjahr bzw. Monat. |
| `--von <YYYY-MM-DD>` / `--bis <YYYY-MM-DD>` | Filter nach Datumsbereich (inklusiv). |
| `--suche <BEGRIFF ...>` / `--suche-und` | Textsuche über Partner, Empfänger, Auftraggeber, Verwendungszweck, Vorgang, Kategorie und Kontoname (standardmäßig ODER, mit `--suche-und` UND). |
| `--ohne <BEGRIFF ...>` (Alias `--exclude`) | Schließt Buchungen aus, die einen der Begriffe enthalten. |
| `--ohne-umbuchungen` | Blendet interne Überträge (eigene IBANs und Umbuchungs-Schlagwörter) aus. |
| `--partner <TEXT>` / `--regex <MUSTER>` | Teilstring-Suche nach Partner bzw. regulärer Ausdruck (case-insensitive). |
| `--nur-ausgaben` / `--nur-einnahmen` | Filter auf Ausgaben (`< 0`) oder Einnahmen (`> 0`). |
| `--min-abs <EUR>` / `--betrag-min <EUR>` / `--betrag-max <EUR>` | Filter nach Absolutbetrag bzw. signierter Betragsspanne. |
| `--konto <TEXT>` | Filter nach Teil der IBAN oder des Kontonamens. |
| `--group-by {monat,jahr,partner,konto,vorgang}` | Gruppierte Auswertung (Anzahl, Einnahmen, Ausgaben, Netto je Gruppe). |
| `--sort {datum,betrag,betrag-abs,anzahl,netto,gruppe}` | Sortierung der Einzelbuchungen oder Gruppen. |
| `--limit <N>` | Begrenzt die Ausgabe (und den Export) auf die ersten `N` Zeilen (z. B. Top-N). |
| `--export <PFAD>` | Exportiert das Ergebnis als `.csv` oder `.xlsx`. |

---

## 10. Tests ausführen

Zur Überprüfung von Parser, Deduplizierung, Lückenerkennung, Kontenaufteilung, Steuer-Filter, Skateboard und Query:

```bash
cd /home/install/dev/konto_auswertung
python3 -m unittest discover -s tests -v
```
