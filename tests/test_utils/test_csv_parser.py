"""CSV parser tests (pure)."""

import datetime as dt
from decimal import Decimal

import pytest

from app.utils import csv_parser
from app.utils.csv_parser import CsvFormatError, parse_amount, parse_csv

D = Decimal


def parse(text: str, **kw: object) -> csv_parser.ParseResult:
    return parse_csv(text.encode(), **kw)  # type: ignore[arg-type]


def test_basic_file() -> None:
    result = parse("date,description,amount\n2026-03-01,Coffee,-4.50\n2026-03-02,Salary,3000\n")
    assert result.errors == []
    assert result.total_rows == 2
    first = result.rows[0]
    assert (first.row, first.date, first.description, first.amount) == (
        2,
        dt.date(2026, 3, 1),
        "Coffee",
        D("-4.50"),
    )
    assert result.rows[1].amount == D("3000")


def test_header_aliases_case_and_extra_columns() -> None:
    result = parse(
        "Posted Date,Memo,AMOUNT,Balance\n2026-03-01,Coffee,-4.50,100\n".replace(
            "Posted Date", "Posting_Date"
        )
    )
    assert [r.description for r in result.rows] == ["Coffee"]


@pytest.mark.parametrize("delimiter", [";", "\t"])
def test_other_delimiters(delimiter: str) -> None:
    text = delimiter.join(["date", "description", "amount"]) + "\n"
    text += delimiter.join(["2026-03-01", "Coffee", "-4.50"]) + "\n"
    assert parse(text).rows[0].amount == D("-4.50")


def test_bom_blank_lines_and_quoted_fields() -> None:
    raw = '﻿date,description,amount\n\n2026-03-01,"Shop, Inc ""Main""",-9.99\n\n'
    result = parse_csv(raw.encode("utf-8"))
    assert result.total_rows == 1
    assert result.rows[0].description == 'Shop, Inc "Main"'


def test_debit_and_credit_columns() -> None:
    result = parse(
        "date,description,debit,credit\n2026-03-01,Coffee,4.50,\n2026-03-02,Pay,,100.00\n"
    )
    assert [r.amount for r in result.rows] == [D("-4.50"), D("100.00")]


def test_debit_and_credit_both_filled_is_an_error() -> None:
    result = parse("date,description,debit,credit\n2026-03-01,x,1.00,2.00\n")
    assert result.rows == []
    assert "both debit and credit" in result.errors[0].message


def test_invert_amounts() -> None:
    result = parse("date,description,amount\n2026-03-01,Purchase,25.00\n", invert_amounts=True)
    assert result.rows[0].amount == D("-25.00")


def test_custom_date_format() -> None:
    result = parse("date,description,amount\n03/15/2026,x,1\n", date_format="%m/%d/%Y")
    assert result.rows[0].date == dt.date(2026, 3, 15)
    bad = parse("date,description,amount\n2026-03-15,x,1\n", date_format="%m/%d/%Y")
    assert "expected format %m/%d/%Y" in bad.errors[0].message


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12", "12"),
        ("-12.5", "-12.5"),
        ("+7.25", "7.25"),
        ("(12.00)", "-12.00"),
        ("$1,234.56", "1234.56"),
        ("-€ 1,000", "-1000"),
        ("£5", "5"),
    ],
)
def test_parse_amount(raw: str, expected: str) -> None:
    assert parse_amount(raw) == D(expected)


@pytest.mark.parametrize("raw", ["abc", "1.234", "1,23", "1.234,56", "12-", "", "1e5"])
def test_parse_amount_rejects(raw: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        parse_amount(raw)


def test_row_errors_carry_file_line_numbers_and_good_rows_survive() -> None:
    text = (
        "date,description,amount\n"
        "2026-03-01,ok,-1.00\n"  # line 2
        "not-a-date,bad date,-1.00\n"  # line 3
        "2026-03-03,,-1.00\n"  # line 4: empty description
        "2026-03-04,zero,0\n"  # line 5
        "2026-03-05,precise,1.234\n"  # line 6
        "2026-03-06,huge,99999999999.00\n"  # line 7
        f"2026-03-07,{'x' * 501},-1.00\n"  # line 8
        "2026-03-08,missing amount,\n"  # line 9
        "2026-03-09,ok again,-2.00\n"  # line 10
    )
    result = parse(text)
    assert [r.row for r in result.rows] == [2, 10]
    assert [e.row for e in result.errors] == [3, 4, 5, 6, 7, 8, 9]
    assert result.total_rows == 9


def test_multiline_quoted_field_reports_its_end_line() -> None:
    result = parse('date,description,amount\n2026-03-01,"two\nlines",abc\n')
    assert result.errors[0].row == 3


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("", "empty"),
        ("   \n\n", "empty"),
        ("description,amount\nx,1\n", "date column"),
        ("date,amount\n2026-03-01,1\n", "description column"),
        ("date,description\n2026-03-01,x\n", "amount column"),
        ("foo,bar\n1,2\n", "date column"),
    ],
)
def test_file_level_problems(text: str, fragment: str) -> None:
    with pytest.raises(CsvFormatError, match=fragment):
        parse(text)


def test_header_only_file_is_valid_but_empty() -> None:
    result = parse("date,description,amount\n")
    assert (result.rows, result.errors, result.total_rows) == ([], [], 0)


def test_non_utf8_and_nul_bytes_rejected() -> None:
    with pytest.raises(CsvFormatError, match="UTF-8"):
        parse_csv(b"date,description,amount\n2026-03-01,caf\xe9,1\n")
    with pytest.raises(CsvFormatError, match="NUL"):
        parse_csv(b"date,description,amount\n2026-03-01,x\x00,1\n")


def test_row_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(csv_parser, "MAX_ROWS", 2)
    parse("date,description,amount\n2026-03-01,a,1\n2026-03-01,b,1\n")
    with pytest.raises(CsvFormatError, match="more than 2 rows"):
        parse("date,description,amount\n2026-03-01,a,1\n2026-03-01,b,1\n2026-03-01,c,1\n")
