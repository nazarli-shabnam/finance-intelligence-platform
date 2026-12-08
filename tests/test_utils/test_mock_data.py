"""Mock data generator tests."""

import datetime as dt

import pytest

from app.utils import mock_data
from app.utils.csv_parser import parse_csv
from app.utils.mock_data import generate_transactions, to_csv

START, END = dt.date(2026, 1, 1), dt.date(2026, 6, 30)


def test_same_seed_same_rows_and_different_seed_differs() -> None:
    a = generate_transactions(100, START, END, seed=1)
    assert a == generate_transactions(100, START, END, seed=1)
    assert a != generate_transactions(100, START, END, seed=2)


def test_count_range_order_and_signs() -> None:
    rows = generate_transactions(200, START, END, seed=3)
    assert len(rows) == 200
    assert all(START <= r.date <= END for r in rows)
    assert [r.date for r in rows] == sorted(r.date for r in rows)
    assert any(r.amount > 0 for r in rows)  # salary
    assert any(r.amount < 0 for r in rows)
    assert all(r.amount != 0 for r in rows)


def test_small_counts_and_invalid_arguments() -> None:
    assert generate_transactions(0, START, END) == []
    assert len(generate_transactions(1, START, END, seed=1)) == 1
    with pytest.raises(ValueError, match="start"):
        generate_transactions(5, END, START)


def test_csv_round_trips_through_the_parser() -> None:
    rows = generate_transactions(300, START, END, seed=4)
    parsed = parse_csv(to_csv(rows).encode())
    assert parsed.errors == []
    assert [(r.date, r.description, r.amount) for r in parsed.rows] == [
        (r.date, r.description, r.amount) for r in rows
    ]


def test_cli_prints_a_valid_csv(capsys: pytest.CaptureFixture[str]) -> None:
    mock_data.main(["--rows", "20", "--seed", "1"])
    parsed = parse_csv(capsys.readouterr().out.encode())
    assert parsed.errors == []
    assert len(parsed.rows) == 20
