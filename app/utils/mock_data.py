"""Seedable fake transactions for demos and tests. Pure: no database.

python -m app.utils.mock_data --rows 500 --seed 1 > sample.csv
"""

import argparse
import datetime as dt
import io
import random
import sys
from collections.abc import Sequence
from decimal import Decimal

from app.utils.csv_parser import ParsedRow

# (weight, merchants, min cents, max cents); amounts are expenses and become negative
_EXPENSES: list[tuple[int, list[str], int, int]] = [
    (30, ["Whole Foods", "Trader Joe's", "Lidl", "Carrefour"], 800, 12000),
    (20, ["Blue Bottle Coffee", "Starbucks", "Local Cafe"], 300, 900),
    (15, ["Uber", "Lyft", "City Transit", "Shell Fuel"], 400, 6000),
    (10, ["Netflix", "Spotify", "Cloud Storage"], 500, 1800),
    (10, ["Amazon", "IKEA", "H&M"], 1500, 15000),
    (10, ["Pharmacy", "Dental Clinic"], 800, 9000),
    (5, ["Cinema", "Concert Tickets", "Steam"], 1000, 8000),
]


def generate_transactions(
    count: int, start: dt.date, end: dt.date, seed: int | None = None
) -> list[ParsedRow]:
    """`count` rows between `start` and `end` inclusive, oldest first.

    Month starts get a salary and a rent payment (while they fit in `count`); the rest are random
    expenses. The same seed always produces the same rows.
    """
    if count < 0 or start > end:
        raise ValueError("count must be >= 0 and start must not be after end")
    rng = random.Random(seed)  # noqa: S311 - not security sensitive
    days = (end - start).days + 1
    rows: list[tuple[dt.date, str, Decimal]] = []

    day = start.replace(day=1)
    while day <= end and len(rows) + 2 <= count:
        if day >= start:
            rows.append((day, "ACME Corp Payroll", Decimal("3200.00")))
            rows.append((day, "Rent - Maple Street", Decimal("-1250.00")))
        day = (day.replace(day=28) + dt.timedelta(days=4)).replace(day=1)

    weights = [w for w, *_ in _EXPENSES]
    while len(rows) < count:
        _, merchants, low, high = rng.choices(_EXPENSES, weights=weights)[0]
        cents = rng.randint(low, high)
        rows.append(
            (
                start + dt.timedelta(days=rng.randrange(days)),
                f"{rng.choice(merchants)} #{rng.randint(100, 999)}",
                -(Decimal(cents) / 100),
            )
        )
    rows.sort(key=lambda r: r[0])
    return [ParsedRow(i + 2, d, desc, amt) for i, (d, desc, amt) in enumerate(rows)]


def to_csv(rows: Sequence[ParsedRow]) -> str:
    """Render rows in the format the importer accepts."""
    out = io.StringIO()
    out.write("date,description,amount\n")
    for r in rows:
        out.write(f'{r.date.isoformat()},"{r.description}",{r.amount}\n')
    return out.getvalue()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Print a CSV of fake transactions.")
    parser.add_argument("--rows", type=int, default=200)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--months", type=int, default=6, help="how far back to go")
    args = parser.parse_args(argv)
    end = dt.date.today()
    start = end - dt.timedelta(days=30 * args.months)
    sys.stdout.write(to_csv(generate_transactions(args.rows, start, end, args.seed)))


if __name__ == "__main__":  # pragma: no cover
    main()
