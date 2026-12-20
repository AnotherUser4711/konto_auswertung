"""Bank CSV parser supporting legacy and modern VR-Bank (Atruvia/Fiducia) formats."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

LEGACY_HEADER_PREFIX = '"Buchungstag";'
MODERN_HEADER_PREFIX = "Bezeichnung Auftragskonto;"
IBAN_FILENAME_RE = re.compile(r"([A-Z]{2}\d{20})")


@dataclass(frozen=True)
class ParsedTransaction:
    """Normalized representation of a single bank transaction."""

    konto_iban: str
    konto_name: str
    buchungstag: date
    valuta: date | None
    valuta_raw: str
    auftraggeber: str
    empfaenger: str
    gegenkonto_iban: str
    gegenkonto_bic: str
    gegenkonto_nr: str
    gegenkonto_blz: str
    vorgang: str
    verwendungszweck: str
    verwendungszweck_raw: str
    kundenreferenz: str
    waehrung: str
    betrag: Decimal
    betrag_cent: int
    saldo_nach_buchung: Decimal | None
    quelldatei: str
    quellzeile: int


@dataclass
class ParsedStatementFile:
    """Parsed contents and balance metadata of a single CSV export."""

    path: Path
    format_name: str
    encoding: str
    konto_iban: str
    konto_name: str
    kontoinhaber: str
    anfangssaldo_datum: date | None
    anfangssaldo: Decimal | None
    endsaldo_datum: date | None
    endsaldo: Decimal | None
    transactions: list[ParsedTransaction] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def transaction_sum(self) -> Decimal:
        return sum((t.betrag for t in self.transactions), Decimal("0.00"))

    @property
    def balance_matches(self) -> bool | None:
        if self.anfangssaldo is None or self.endsaldo is None:
            return None
        return self.anfangssaldo + self.transaction_sum == self.endsaldo


def decode_bytes(raw: bytes) -> tuple[str, str]:
    """Decode CSV bytes trying UTF-8 (with/without BOM) before cp1252."""
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise ValueError("Unable to decode CSV with utf-8-sig, utf-8, or cp1252")


def parse_german_decimal(value: str) -> Decimal:
    """Parse a German-formatted number string (e.g. '1.234,56') into Decimal."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Empty decimal string")
    normalized = cleaned.replace(".", "").replace(",", ".")
    try:
        return Decimal(normalized)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid German decimal: {value!r}") from exc


def parse_german_date(value: str) -> tuple[date | None, str]:
    """Parse DD.MM.YYYY; returns (None, raw) for non-calendar dates like 30.02.2021."""
    raw = value.strip()
    if not raw:
        return None, ""
    try:
        return datetime.strptime(raw, "%d.%m.%Y").date(), raw
    except ValueError:
        return None, raw


def unwrap_fiducia_verwendungszweck(raw_field: str) -> tuple[str, str]:
    """Split legacy 'Vorgang/Verwendungszweck' into (vorgang, unwrapped_verwendungszweck).

    Line 0 is the booking type (e.g. UEBERWEISUNG). Subsequent lines are MT940
    fields wrapped at 27 characters; lines of length >= 26 usually wrap mid-word
    and are rejoined without a space, while shorter lines end a logical field.
    """
    lines = [line.rstrip("\r") for line in raw_field.split("\n")]
    if not lines:
        return "", ""
    vorgang = " ".join(lines[0].split())
    rest = [line for line in lines[1:] if line.strip() != ""]
    if not rest:
        return vorgang, ""

    chunks: list[str] = [rest[0].strip()]
    for prev_line, curr_line in zip(rest, rest[1:]):
        sep = "" if len(prev_line) >= 26 else " "
        chunks.append(sep + curr_line.strip())

    unwrapped = " ".join("".join(chunks).split())
    return vorgang, unwrapped


def _infer_iban_from_filename(path: Path) -> str:
    match = IBAN_FILENAME_RE.search(path.name)
    return match.group(1) if match else ""


def _parse_legacy_vr(path: Path, text: str, encoding: str) -> ParsedStatementFile:
    lines = text.splitlines()
    header_idx = next(
        (i for i, line in enumerate(lines) if line.startswith(LEGACY_HEADER_PREFIX)),
        None,
    )
    if header_idx is None:
        raise ValueError(f"Missing legacy header in {path}")

    meta_rows = list(csv.reader(io.StringIO("\n".join(lines[:header_idx])), delimiter=";", quotechar='"'))
    meta_map: dict[str, str] = {}
    kontoinhaber = ""
    konto_nr = ""
    blz = ""
    for row in meta_rows:
        for idx, cell in enumerate(row):
            key = cell.strip().rstrip(":")
            if key and idx + 1 < len(row) and row[idx + 1].strip():
                meta_map[key] = row[idx + 1].strip()
    kontoinhaber = meta_map.get("Kontoinhaber", "")
    konto_nr = meta_map.get("Konto", "")
    blz = meta_map.get("BLZ", "")
    konto_iban = _infer_iban_from_filename(path)
    if not konto_iban and blz and konto_nr:
        konto_iban = f"{blz}/{konto_nr}"

    body_text = "\n".join(lines[header_idx:])
    reader = csv.reader(io.StringIO(body_text), delimiter=";", quotechar='"')
    header = next(reader, None)
    if not header or len(header) < 13:
        raise ValueError(f"Unexpected legacy header columns in {path}: {header}")

    statement = ParsedStatementFile(
        path=path,
        format_name="vr_legacy_fiducia",
        encoding=encoding,
        konto_iban=konto_iban,
        konto_name=f"Konto {konto_nr}" if konto_nr else konto_iban,
        kontoinhaber=kontoinhaber,
        anfangssaldo_datum=None,
        anfangssaldo=None,
        endsaldo_datum=None,
        endsaldo=None,
    )

    for line_offset, row in enumerate(reader, start=header_idx + 2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) < 13:
            statement.warnings.append(f"Line {line_offset}: unexpected column count {len(row)}")
            continue

        b_date, b_raw = parse_german_date(row[0])
        v_date, v_raw = parse_german_date(row[1])
        label = row[9].strip()
        sh = row[12].strip().upper()
        amt = parse_german_decimal(row[11])
        if sh == "S":
            amt = -amt
        elif sh != "H":
            raise ValueError(f"{path}:{line_offset}: unexpected S/H flag {sh!r}")

        if not v_raw and label in ("Anfangssaldo", "Endsaldo"):
            if label == "Anfangssaldo":
                statement.anfangssaldo_datum = b_date
                statement.anfangssaldo = amt
            else:
                statement.endsaldo_datum = b_date
                statement.endsaldo = amt
            continue

        if b_date is None:
            raise ValueError(f"{path}:{line_offset}: invalid Buchungstag {b_raw!r}")
        if v_date is None and v_raw:
            statement.warnings.append(
                f"{path.name}:{line_offset}: non-calendar Valuta {v_raw!r} kept in valuta_raw"
            )

        vorgang, verwendungszweck = unwrap_fiducia_verwendungszweck(row[8])
        cent = int((amt * 100).to_integral_exact())
        statement.transactions.append(
            ParsedTransaction(
                konto_iban=konto_iban,
                konto_name=statement.konto_name,
                buchungstag=b_date,
                valuta=v_date,
                valuta_raw=v_raw,
                auftraggeber=row[2].strip(),
                empfaenger=row[3].strip(),
                gegenkonto_nr=row[4].strip(),
                gegenkonto_iban=row[5].strip(),
                gegenkonto_blz=row[6].strip(),
                gegenkonto_bic=row[7].strip(),
                vorgang=vorgang,
                verwendungszweck=verwendungszweck,
                verwendungszweck_raw=row[8],
                kundenreferenz=row[9].strip(),
                waehrung=row[10].strip(),
                betrag=amt,
                betrag_cent=cent,
                saldo_nach_buchung=None,
                quelldatei=path.name,
                quellzeile=line_offset,
            )
        )

    return statement


def _parse_modern_vr(path: Path, text: str, encoding: str) -> ParsedStatementFile:
    reader = csv.DictReader(io.StringIO(text), delimiter=";", quotechar='"')
    if not reader.fieldnames:
        raise ValueError(f"Empty modern CSV {path}")

    statement = ParsedStatementFile(
        path=path,
        format_name="vr_modern_atruvia",
        encoding=encoding,
        konto_iban=_infer_iban_from_filename(path),
        konto_name="",
        kontoinhaber="",
        anfangssaldo_datum=None,
        anfangssaldo=None,
        endsaldo_datum=None,
        endsaldo=None,
    )

    for idx, row in enumerate(reader, start=2):
        if not any((v or "").strip() for v in row.values()):
            continue
        b_date, b_raw = parse_german_date(row.get("Buchungstag", ""))
        v_date, v_raw = parse_german_date(row.get("Valutadatum", ""))
        if b_date is None:
            raise ValueError(f"{path}:{idx}: invalid Buchungstag {b_raw!r}")
        if v_date is None and v_raw:
            statement.warnings.append(
                f"{path.name}:{idx}: non-calendar Valuta {v_raw!r} kept in valuta_raw"
            )

        amt = parse_german_decimal(row.get("Betrag", ""))
        saldo_raw = (row.get("Saldo nach Buchung") or "").strip()
        saldo = parse_german_decimal(saldo_raw) if saldo_raw else None
        iban = (row.get("IBAN Auftragskonto") or "").strip() or statement.konto_iban
        konto_name = (row.get("Bezeichnung Auftragskonto") or "").strip()
        if iban and not statement.konto_iban:
            statement.konto_iban = iban
        if konto_name and not statement.konto_name:
            statement.konto_name = konto_name

        cent = int((amt * 100).to_integral_exact())
        verwend_raw = row.get("Verwendungszweck") or ""
        statement.transactions.append(
            ParsedTransaction(
                konto_iban=iban,
                konto_name=konto_name,
                buchungstag=b_date,
                valuta=v_date,
                valuta_raw=v_raw,
                auftraggeber=konto_name,
                empfaenger=(row.get("Name Zahlungsbeteiligter") or "").strip(),
                gegenkonto_nr="",
                gegenkonto_iban=(row.get("IBAN Zahlungsbeteiligter") or "").strip(),
                gegenkonto_blz="",
                gegenkonto_bic=(row.get("BIC (SWIFT-Code) Zahlungsbeteiligter") or "").strip(),
                vorgang=(row.get("Buchungstext") or "").strip(),
                verwendungszweck=" ".join(verwend_raw.split()),
                verwendungszweck_raw=verwend_raw,
                kundenreferenz="",
                waehrung=(row.get("Waehrung") or "").strip(),
                betrag=amt,
                betrag_cent=cent,
                saldo_nach_buchung=saldo,
                quelldatei=path.name,
                quellzeile=idx,
            )
        )

    return statement


def parse_csv_file(path: Path) -> ParsedStatementFile:
    """Detect format and parse a VR-Bank CSV statement file."""
    raw = path.read_bytes()
    text, encoding = decode_bytes(raw)
    lines = text.splitlines()
    if any(line.startswith(LEGACY_HEADER_PREFIX) for line in lines[:25]):
        return _parse_legacy_vr(path, text, encoding)
    if lines and lines[0].startswith(MODERN_HEADER_PREFIX):
        return _parse_modern_vr(path, text, encoding)
    raise ValueError(f"Unrecognized CSV format in {path}")
