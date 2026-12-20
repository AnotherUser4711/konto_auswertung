# Strukturierter Plan: Auswertung von Kontoauszügen (CSV)

Dieses Dokument fasst die besprochenen Werkzeuge, technischen Besonderheiten von Bank-CSV-Dateien und einen schrittweisen Umsetzungsplan zusammen.  
**Gewählter Startpunkt:** Python (lokal, datenschutzfreundlich, flexibel) – mit der Option, später je nach Bedarf weitere Werkzeuge aus der Übersicht zu ergänzen.

---

## 1. Übersicht der empfohlenen Werkzeuge & Ansätze

| Kategorie | Werkzeug / Sprache | Stärken | Wann sinnvoll? |
| :--- | :--- | :--- | :--- |
| **Allrounder (Start)** | **Python + `pandas`** | Sehr flexibel, stark bei Text-/Regelverarbeitung, riesiges Ökosystem für Berichte & Grafiken | Standardwahl für Datenbereinigung, Kategorisierung und wiederverwendbare Auswerteskripte (kleine bis mittlere Datenmengen) |
| **Performance-Upgrade** | **Python + `polars`** | Deutlich schneller & speicherschonender als `pandas`, nutzt alle CPU-Kerne | Wenn viele Jahre an Transaktionen oder sehr große CSV-Dateien ausgewertet werden sollen |
| **SQL-Analyse** | **DuckDB** | Direkte SQL-Abfragen auf CSV-Dateien ohne vorherigen Datenbankimport, extrem schnell | Für komplexe Abfragen/Aggregationen per SQL oder als performante Abfrage-Engine innerhalb von Python |
| **Terminal / Ad-hoc** | **`qsv` / `csvkit` / `awk`** | Schnelle Einzeiler ohne vollständiges Skript | Für kurze Vorab-Checks (Zeilen zählen, Spalten prüfen, schnell filtern/sortieren) |
| **Statistik & Plots** | **R (`tidyverse` / `data.table`)** | Sehr stark bei Statistik und publikationsreifen Diagrammen (`ggplot2`) | Wenn der Fokus auf statistischen Auswertungen oder besonderen Visualisierungen liegt |
| **Plain-Text Accounting** | **`hledger` / `beancount`** | Echte doppelte Buchführung aus Text-/CSV-Importen, langfristig revisionssicher | Als späterer Ausbau für vollständige Vermögens- und Finanzbuchhaltung im Terminal |
| **Fertige lokale Apps** | **Actual Budget / HomeBank** | Grafische Oberfläche, fertige Import-Assistenten und Regel-Engines | Wenn zusätzlich oder alternativ eine fertige UI gewünscht ist |
| **Sichtprüfung** | **LibreOffice Calc / Excel** | Schneller visueller Überblick bei kleinen Dateien | Nur zur schnellen Kontrolle (Vorsicht bei automatischer Datums-/Zahlenumwandlung und fehlender Automatisierung) |

---

## 2. Typische Eigenheiten von Bank-CSV-Dateien

Vor der eigentlichen Auswertung müssen bei deutschen/europäischen Kontoauszügen meist folgende Punkte berücksichtigt werden:

1. **Zeichensatz (Encoding):** Häufig `cp1252` / `latin1` oder `utf-8-sig` (mit BOM) statt reinem `utf-8` (wichtig für Umlaute im Verwendungszweck).
2. **Trennzeichen:** Meist Semikolon (`;`) statt Komma (`,`).
3. **Zahlenformat:** Deutsches Format mit Tausenderpunkt und Dezimalkomma (`1.234,56`).
4. **Kopf- und Fußzeilen:** Viele Banken (z. B. Sparkasse, DKB, ING, Volksbank) stellen Kontometadaten vor die eigentliche Tabelle oder Summenzeilen ans Ende (`skiprows` / Filterung nötig).
5. **Datumsformat:** Meist `TT.MM.JJJJ` (`dayfirst=True`), teils getrennt in *Buchungsdatum* und *Wertstellung (Valuta)*.
6. **Duplikate & Überlappungen:** Bei regelmäßigen Exporten können sich Zeiträume überschneiden – eine eindeutige Erkennung doppelter Buchungen (z. B. über Hash aus Datum, Betrag, Empfänger, Verwendungszweck) sollte eingeplant werden.
7. **Rechengenauigkeit:** Für exakte Summen empfiehlt sich entweder die Umrechnung in ganze Cent (`int`) oder `Decimal`, um Rundungsabweichungen bei Gleitkommazahlen zu vermeiden.

---

## 3. Stufenplan für die Umsetzung

### Phase 1: Projektbasis & Rohdaten-Inspektion (Python)
* **Ziel:** Kontoauszüge reproduzierbar und fehlerfrei einlesen.
* **Schritte:**
  * Python-Umgebung aufsetzen (z. B. `venv` mit `pandas`, optional `openpyxl` für Excel-Export).
  * Ordnerstruktur anlegen, sodass Rohdaten strikt von Skripten und Ausgaben getrennt bleiben.
  * Bank-spezifischen Parser schreiben (Encoding, Trennzeichen, `skiprows`, Spaltennamen vereinheitlichen).
  * Normalisiertes Datenmodell definieren (z. B. `datum`, `betrag`, `empfaenger`, `verwendungszweck`, `iban`, `konto`, `kategorie`).
  * Optional vorab im Terminal mit `head` oder `qsv`/`csvkit` einen schnellen Blick auf die Spaltenstruktur werfen.

### Phase 2: Datenbereinigung & Deduplizierung
* **Ziel:** Saubere, eindeutige Transaktionsbasis über mehrere Export-Dateien hinweg.
* **Schritte:**
  * Mehrere CSV-Dateien (z. B. verschiedene Monate oder Konten) zusammenführen.
  * Überlappende Zeiträume automatisch deduplizieren.
  * Umbuchungen zwischen eigenen Konten markieren, damit sie Einnahmen/Ausgaben nicht künstlich aufblähen.

### Phase 3: Regelbasierte Kategorisierung
* **Ziel:** Transaktionen automatisch Gruppen zuordnen.
* **Schritte:**
  * Externe Regeldatei (z. B. JSON, YAML oder CSV) statt hartkodierter Regeln im Code anlegen.
  * Zuordnung über Stichworte, reguläre Ausdrücke (RegEx) auf Empfänger/Verwendungszweck oder über die IBAN.
  * Restkategorie „Unbekannt / Prüfen“ ausgeben, um Regeln iterativ zu verfeinern.

### Phase 4: Auswertung & Berichte
* **Ziel:** Konkrete Erkenntnisse gewinnen.
* **Mögliche Auswertungen:**
  * Monatlicher Cashflow (Einnahmen, Ausgaben, Saldo, Sparquote).
  * Ausgabenaufschlüsselung nach Kategorien (monatlich & jährlich).
  * Erkennung wiederkehrender Buchungen (Abos, Verträge, Fixkosten).
  * Export als übersichtliche Tabelle (Markdown/CSV/Excel) oder Diagramme (`matplotlib` / `seaborn` / `plotly`).

### Phase 5: Optionale Erweiterung durch weitere Werkzeuge
Sobald die Python-Basis stabil läuft, lässt sich gezielt eines der alternativen Werkzeuge ergänzen:
* **Option A – DuckDB ergänzen:** Bereinigte Transaktionen als Parquet/CSV speichern und komplexe Ad-hoc-Abfragen per SQL direkt über DuckDB (auch aus Python heraus) fahren.
* **Option B – `polars` statt `pandas`:** Falls viele Dateien/Jahre zusammenkommen und Geschwindigkeit wichtiger wird.
* **Option C – Plain-Text Accounting (`hledger` / `beancount`):** Den Python-Parser nutzen, um bereinigte Bankdaten direkt ins Ledger-Format zu konvertieren – ideal für langfristige doppelte Buchführung (Kontostände, Depots, Schulden).
* **Option D – Grafische Oberfläche (Actual Budget / HomeBank):** Die in Python vereinheitlichten/bereinigten CSVs in ein lokales Finanz-Tool importieren, wenn eine interaktive Budget-UI gewünscht ist.

---

## 4. Vorgeschlagene Ordnerstruktur für den Start

```text
finanz-auswertung/
├── data/
│   ├── raw/            # Unveränderte Original-CSVs der Bank(en)
│   └── processed/      # Bereinigte & zusammengeführte Daten
├── config/
│   └── rules.yaml      # Kategorisierungsregeln (Empfänger / Stichworte / IBAN)
├── src/
│   ├── parser.py       # Einlesen & Normalisieren je Bankformat
│   ├── categorize.py   # Anwendung der Regeln & Umbuchungs-Erkennung
│   └── report.py       # Kennzahlen, Tabellen & Diagramme
├── output/             # Generierte Berichte (Excel, CSV, Grafiken)
└── kontoauswertung-plan.md
```

---

## 5. Datenschutz-Hinweis

* Alle genannten Werkzeuge arbeiten **vollständig lokal**.
* Falls später Git zur Versionierung genutzt wird, sollten `data/` und `output/` konsequent per `.gitignore` ausgeschlossen werden, damit keine Kontoauszüge versehentlich in Repositories landen.
