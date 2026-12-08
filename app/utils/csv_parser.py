"""Parse bank CSV exports into validated transaction rows. Pure: no database, no I/O.

Header names are matched case-insensitively against a few common aliases. Amounts come from one
`amount` column, or from `debit` and `credit` columns. Each bad row is reported with its line
number; problems with the file as a whole raise `CsvFormatError`.
"""

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

MAX_ROWS = 10_000
MAX_DESCRIPTION_LENGTH = 500
MAX_ABS_AMOUNT = Decimal(10) ** 10  # fits Numeric(12, 2)

DATE_ALIASES = ("date", "posted", "posting date", "transaction date", "posted date")
DESCRIPTION_ALIASES = ("description", "memo", "details", "payee", "narrative")
AMOUNT_ALIASES = ("amount",)
DEBIT_ALIASES = ("debit", "withdrawal", "withdrawals")
CREDIT_ALIASES = ("credit", "deposit", "deposits")

_PLAIN = re.compile(r"^\d+(\.\d+)?$")
_THOUSANDS = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$")
_CURRENCY = re.compile(r"[$€£¥\s]")


class CsvFormatError(ValueError):
    """The file as a whole cannot be imported."""


@dataclass(frozen=True)
class ParsedRow:
    row: int  # 1-based line number in the file (the header is row 1)
    date: dt.date
    description: str
    amount: Decimal  # signed: income > 0, expense < 0


@dataclass(frozen=True)
class RowError:
    row: int
    message: str


@dataclass
class ParseResult:
    rows: list[ParsedRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)
    total_rows: int = 0


def _normalize(header: str) -> str:
    return re.sub(r"[\s_]+", " ", header.strip().lower())


def _find(headers: list[str], aliases: tuple[str, ...]) -> int | None:
    for alias in aliases:
        if alias in headers:
            return headers.index(alias)
    return None


def _sniff_delimiter(header_line: str) -> str:
    counts = {d: header_line.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def parse_amount(raw: str) -> Decimal:
    """Parse `1,234.56`, `-12.00`, `(12.00)`, `$5` and similar. Raises ValueError."""
    text = _CURRENCY.sub("", raw)
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1]
    if text.startswith("-"):
        negative, text = True, text[1:]
    elif text.startswith("+"):
        text = text[1:]
    if not (_PLAIN.match(text) or _THOUSANDS.match(text)):
        raise ValueError(f"unrecognised amount {raw!r}")
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:  # pragma: no cover - the patterns above already guarantee a number
        raise ValueError(f"unrecognised amount {raw!r}") from None
    if value.as_tuple().exponent < -2:  # type: ignore[operator]
        raise ValueError("amounts may have at most two decimal places")
    return -value if negative else value


def _parse_date(raw: str, date_format: str | None) -> dt.date:
    try:
        if date_format:
            return dt.datetime.strptime(raw.strip(), date_format).date()
        return dt.date.fromisoformat(raw.strip())
    except ValueError:
        hint = f"expected format {date_format}" if date_format else "expected YYYY-MM-DD"
        raise ValueError(f"invalid date {raw!r} ({hint})") from None


def parse_csv(
    data: bytes, *, date_format: str | None = None, invert_amounts: bool = False
) -> ParseResult:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CsvFormatError("The file must be UTF-8 encoded") from None
    if "\x00" in text:
        raise CsvFormatError("The file contains NUL bytes and does not look like a CSV")
    if not text.strip():
        raise CsvFormatError("The file is empty")

    first_line = text.lstrip("\r\n").split("\n", 1)[0]
    reader = csv.reader(io.StringIO(text), delimiter=_sniff_delimiter(first_line))
    try:
        header = next(reader)
    except StopIteration:  # pragma: no cover - empty text was rejected above
        raise CsvFormatError("The file is empty") from None
    headers = [_normalize(h) for h in header]

    date_col = _find(headers, DATE_ALIASES)
    desc_col = _find(headers, DESCRIPTION_ALIASES)
    amount_col = _find(headers, AMOUNT_ALIASES)
    debit_col = _find(headers, DEBIT_ALIASES)
    credit_col = _find(headers, CREDIT_ALIASES)
    has_split = debit_col is not None or credit_col is not None
    if date_col is None or desc_col is None or (amount_col is None and not has_split):
        missing = []
        if date_col is None:
            missing.append(f"a date column ({', '.join(DATE_ALIASES)})")
        if desc_col is None:
            missing.append(f"a description column ({', '.join(DESCRIPTION_ALIASES)})")
        if amount_col is None and not has_split:
            missing.append("an amount column, or debit and credit columns")
        raise CsvFormatError("Missing " + "; ".join(missing))

    def cell(values: list[str], index: int | None) -> str:
        return values[index].strip() if index is not None and index < len(values) else ""

    result = ParseResult()
    for values in reader:
        if not any(v.strip() for v in values):
            continue  # blank line
        result.total_rows += 1
        if result.total_rows > MAX_ROWS:
            raise CsvFormatError(f"The file has more than {MAX_ROWS} rows")
        line = reader.line_num
        try:
            date = _parse_date(cell(values, date_col), date_format)
            description = cell(values, desc_col)
            if not description:
                raise ValueError("description is empty")
            if len(description) > MAX_DESCRIPTION_LENGTH:
                raise ValueError(f"description is longer than {MAX_DESCRIPTION_LENGTH} characters")
            if amount_col is not None and cell(values, amount_col):
                amount = parse_amount(cell(values, amount_col))
            else:
                debit, credit = cell(values, debit_col), cell(values, credit_col)
                if debit and credit and parse_amount(debit) != 0 and parse_amount(credit) != 0:
                    raise ValueError("both debit and credit are filled in")
                if debit and parse_amount(debit) != 0:
                    amount = -abs(parse_amount(debit))
                elif credit and parse_amount(credit) != 0:
                    amount = abs(parse_amount(credit))
                else:
                    amount = Decimal(0)
            if invert_amounts:
                amount = -amount
            if amount == 0:
                raise ValueError("amount is missing or zero")
            if abs(amount) >= MAX_ABS_AMOUNT:
                raise ValueError("amount is too large")
        except ValueError as exc:
            result.errors.append(RowError(line, str(exc)))
            continue
        result.rows.append(ParsedRow(line, date, description, amount))
    return result
