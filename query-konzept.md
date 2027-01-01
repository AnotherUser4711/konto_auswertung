# Diskussionspapier: Abfrage-Werkzeug (`src/query.py`)

## Kontext: Zweistufiger Ansatz
- **Stufe 1 (jetzt):** Schnelle, direkte Auswertungen und Ad-hoc-Abfragen per Skript auf den konsolidierten `*_transactions.csv`-Dateien – ohne Einarbeitungszeit in eine externe Finanz-App.
- **Stufe 2 (später):** Bei Bedarf Import der bereits erzeugten `*_actual.csv` (Actual Budget) oder `*_homebank.csv` (HomeBank) ohne doppelte Vorarbeit.

---

## 1. Datenquellen
- **Bereits im Entwurf (`src/query.py`):**
  - Einzelne `*_transactions.csv`-Dateien oder ganze Ordner (z. B. `data/processed/eh`).
- **Diskussionspunkt:**
  - **Manuelle Bargeld-Datei (`data/manual/bargeld.csv`) mit einlesen:** Sie hat ein schlankeres Spaltenformat (`buchungstag,empfaenger,betrag,verwendungszweck,kategorie,konto_name,waehrung`). Über einen kleinen Adapter könnte `query` auch Bargeldkäufe gemeinsam mit den Bankkonten auswerten.

---

## 2. Filter-Optionen
- **Bereits im Entwurf:**
  - **Zeitraum:** `--jahr`, `--monat` (z. B. `2024-03`), `--von` / `--bis` (`YYYY-MM-DD`)
  - **Text & Partner:** `--suche` (mehrere Begriffe per ODER), `--partner`, `--regex`
  - **Betrag & Richtung:** `--nur-ausgaben`, `--nur-einnahmen`, `--min-abs` (z. B. alles ab `100 €`), `--betrag-min` / `--betrag-max`
  - **Konto:** `--konto` (Teil der IBAN oder Kontoname)
- **Mögliche Erweiterungen für die Praxis:**
  1. **`--exclude` / `--ohne`:** Bestimmte Begriffe ausschließen (z. B. `--suche rewe --ohne getraenke` oder `--ohne umbuchung`).
  2. **UND-Suche vs. ODER-Suche:** Aktuell prüft `--suche A B`, ob *A oder B* vorkommt. Optional könnte man auch *A und B* unterstützen.
  3. **`--ohne-umbuchungen`:** Überträge zwischen eigenen Konten (z. B. Giro ↔ Tagesgeld/Sparbuch) automatisch erkennen oder per Keyword/IBAN ausblenden, damit bei mehrkontigen Abfragen Brutto-Einnahmen und -Ausgaben nicht künstlich erhöht werden.

---

## 3. Auswertungen & Gruppierungen (`--group-by`)
- **Bereits im Entwurf:**
  - **Einzelbuchungen:** Tabellarische Ansicht, sortierbar nach Datum (`--sort datum`), Betrag (`--sort betrag`) oder Betragshöhe (`--sort betrag-abs`).
  - **Gruppierungen (`--group-by`):**
    - `monat` / `jahr`: Anzahl, Einnahmen, Ausgaben und Netto je Zeitraum.
    - `partner`: Gesamtsumme pro Empfänger/Auftraggeber.
    - `konto`: Verteilung je IBAN/Kontoname.
    - `vorgang`: Verteilung nach Buchungsart (Lastschrift, Überweisung, Kartenzahlung, Bargeldabhebung …).
- **Optionale Ideen:**
  - **Top-N-Auswertung:** z. B. „Top 10 Empfänger“ oder „Top 10 größte Einzelausgaben“ (geht bereits über `--sort` + `--limit`, könnte aber als Shortcut angeboten werden).
  - **Abo-/Fixkosten-Erkennung:** Partner erkennen, die regelmäßig (z. B. monatlich/vierteljährlich) mit gleichem oder ähnlichem Betrag abbuchen.
  - **Kategorien-Integration:** Optionales Anwenden von `config/steuer_regeln.yaml` (oder einer allgemeinen `config/kategorien.yaml`), um auch nach Oberbegriffen (z. B. *Lebensmittel*, *Versicherungen*) gruppieren zu können.

---

## 4. Bedienung & Ausgabe
- **Bereits im Entwurf:**
  - Übersichtliche Terminal-Tabelle mit Zusammenfassungszeile (*Treffer, Einnahmen, Ausgaben, Netto*).
  - Optionaler Export als `.csv` oder `.xlsx` (`--export`).
- **Diskussionspunkte:**
  1. **CLI-Flags vs. interaktiver Modus:** Reicht der direkte Aufruf mit Parametern (`python3 -m src.query ...`), oder ist ein optionaler interaktiver Modus (`--interaktiv`) sinnvoll, der Jahr, Suchbegriff und Gruppierung Schritt für Schritt abfragt?
  2. **Gespeicherte Standardabfragen / Presets:** z. B. vordefinierte Abfragen in einer kleinen Config oder als Kurzbefehle (etwa `monatsuebersicht`, `grosse_ausgaben`, `fixkosten`).

---

## Offene Fragen zur Entscheidung
1. Soll `data/manual/bargeld.csv` direkt mit abgefragt werden können?
2. Sind `--ohne` (Ausschlussbegriffe) und `--ohne-umbuchungen` gewünscht?
3. Ist eine Fixkosten-/Abo-Auswertung oder eine allgemeine Kategorien-YAML zusätzlich zur Steuer-YAML sinnvoll?
4. Reicht die reine CLI-Steuerung oder ist ein einfacher interaktiver Modus gewünscht?
