# VR-Bank CSV-Exportformate & Besonderheiten

Dieses Dokument hält die technischen Unterschiede zwischen den im Projekt vorkommenden VR-Bank-CSV-Exporten fest – insbesondere die unterschiedliche Bedeutung der Spalten `auftraggeber` und `empfaenger`.

---

## 1. Übersicht der drei Rohformate

| Merkmal | 1. Fiducia Legacy (ca. 2020–2022) | 2. Atruvia 2024 (19 Spalten) | 3. Atruvia ab 2025 (18 Spalten) |
|---|---|---|---|
| **Encoding** | `cp1252` | `utf-8` (ohne BOM) | `utf-8-sig` (mit BOM) |
| **Header-Start** | 12 Metadaten-/Leerzeilen vor `"Buchungstag";` | `Bezeichnung Auftragskonto;` | `Bezeichnung Auftragskonto;` |
| **Betragsformat** | Positiver Betrag + separates `S`/`H`-Feld | Signierter `Betrag` (`-` / `+`) | Signierter `Betrag` (`-` / `+`) |
| **Zusatzspalten** | `Anfangssaldo`/`Endsaldo`-Zeilen am Ende | `Kategorie`, `Steuerrelevant` | `Gekennzeichneter Umsatz` |
| **Besonderheiten** | 27-Zeichen-Umbrüche im Verwendungszweck; teils `30.02.` als Valuta | `Saldo nach Buchung` pro Zeile | `Saldo nach Buchung` pro Zeile |

---

## 2. Wichtiger Unterschied: `auftraggeber` vs. `empfaenger`

Obwohl unsere bereinigten `*_transactions.csv`-Dateien immer dieselben 22 Spalten haben, unterscheidet sich die **Rolle der beiden Namensspalten** je nach Herkunftsformat:

### A) Altes Fiducia-Format (2020–2022, z. B. `elfriede`)
- **Ausgabe (`betrag < 0`):** Der externe Geschäftspartner steht in `empfaenger`.
- **Einnahme (`betrag > 0`):** Der externe Absender steht häufig in `auftraggeber`, während der eigene Kontoinhaber in `empfaenger` steht.

### B) Neues Atruvia-Format (ab 2024, z. B. `eh`)
In den Atruvia-CSV-Dateien gibt es die Spalten **„Name Auftraggeber“** und **„Name Zahlungsbeteiligter“** (vom Parser in [parser.py](file:///home/install/dev/konto_auswertung/src/parser.py) auf `auftraggeber` und `empfaenger` abgebildet):
- **`auftraggeber` („Name Auftraggeber“):** Enthält **immer** den eigenen Kontoinhaber (`konto_name`) – sowohl bei Ausgaben als auch bei Einnahmen.
- **`empfaenger` („Name Zahlungsbeteiligter“):** Enthält **immer** die externe Gegenpartei – sowohl bei Ausgaben als auch bei Einnahmen.

---

## 3. Regel für Auswertungsskripte (Partner-Erkennung)

Eine bloße Prüfung auf das Betragsvorzeichen (`if betrag < 0: empfaenger else: auftraggeber`) funktioniert **nur beim alten Fiducia-Format**, liefert aber beim neuen Atruvia-Format bei Einnahmen fälschlich den eigenen Kontonamen statt des externen Partners.

**Zuverlässige Regel (umgesetzt in `_extract_partner` in [skateboard.py](file:///home/install/dev/konto_auswertung/src/skateboard.py#L14-L24)):**
1. Prüfen, ob `auftraggeber` dem eigenen `konto_name` entspricht → dann `empfaenger` verwenden.
2. Prüfen, ob `empfaenger` dem eigenen `konto_name` entspricht → dann `auftraggeber` verwenden.
3. Fallback: `empfaenger` bevorzugen, sonst `auftraggeber`.

*(Hinweis: Bei der Weiterentwicklung von [query.py](file:///home/install/dev/konto_auswertung/src/query.py) und den Exporten in [cleaner.py](file:///home/install/dev/konto_auswertung/src/cleaner.py) sollte dieselbe Logik übernommen werden.)*
