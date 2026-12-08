# Finance Intelligence Platform

[![CI](https://github.com/nazarli-shabnam/finance-intelligence-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/nazarli-shabnam/finance-intelligence-platform/actions/workflows/ci.yml)

A self-hosted REST API for tracking personal finances. You keep accounts and transactions in your own PostgreSQL database; nothing is sent to a third-party service. The longer-term goal is to put the kind of analysis banks run internally (automatic categorization, a financial health score, anomaly detection) behind a small API you control.

Built with FastAPI, async SQLAlchemy 2.0, PostgreSQL and Alembic.

## Status

The project is under active development, one vertical slice at a time. Each slice ships with tests and goes through the CI pipeline before it is merged.

| Area | State |
| --- | --- |
| Authentication (JWT access and refresh tokens) | Done |
| Accounts with computed balances | Done |
| Categories (hierarchical, with defaults) | Done |
| Transactions (filtering, search, pagination) | Done |
| Rule-based categorization (keyword, regex, amount) | Done |
| CSV import and mock data generator | Done |
| Financial health score | Done |
| Spending insights (by category, monthly) | Done |
| Rate limiting, request logging, error handling | Done |

## Getting started

You need Python 3.11 or newer and Docker.

```bash
git clone https://github.com/nazarli-shabnam/finance-intelligence-platform.git
cd finance-intelligence-platform

python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt

cp .env.example .env
# Put a real secret in .env:
python -c "import secrets; print(secrets.token_urlsafe(48))"

docker compose -f docker/docker-compose.yml up -d postgres
alembic upgrade head
uvicorn app.main:app --reload --no-access-log
```

The database listens on host port 5433 so it does not clash with a PostgreSQL install on the default port. The API is at <http://localhost:8000>, with interactive docs at `/docs` and `/redoc`.

### Trying it out

```bash
# Create a user and log in
curl -X POST localhost:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email": "me@example.com", "password": "a-long-password"}'

TOKEN=$(curl -s -X POST localhost:8000/api/v1/auth/login \
  -d 'username=me@example.com&password=a-long-password' | python -c "import sys, json; print(json.load(sys.stdin)['access_token'])")

# Create an account and list your accounts with their balances
curl -X POST localhost:8000/api/v1/accounts \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "Everyday", "type": "checking", "currency": "USD"}'

curl localhost:8000/api/v1/accounts -H "Authorization: Bearer $TOKEN"
```

## API

All routes are under `/api/v1`. Everything except registration, login, refresh and the health check requires a bearer token.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/auth/register` | Create a user (409 if the email is taken) |
| POST | `/auth/login` | Exchange email and password for access and refresh tokens |
| POST | `/auth/refresh` | Exchange a refresh token for a new pair |
| GET | `/auth/me` | The authenticated user |
| GET, POST | `/accounts` | List or create your accounts |
| GET, PATCH, DELETE | `/accounts/{id}` | Read, rename or delete one account |
| GET, POST | `/categories` | List (as a tree) or create categories |
| GET, PATCH, DELETE | `/categories/{id}` | Read, edit or delete one category |
| GET, POST | `/transactions` | List (filter, search, sort, paginate) or create transactions |
| GET, PATCH, DELETE | `/transactions/{id}` | Read, edit or delete one transaction |
| GET, POST | `/categorization-rules` | List (in evaluation order) or create rules |
| GET, PATCH, DELETE | `/categorization-rules/{id}` | Read, edit or delete one rule |
| POST | `/transactions/categorize` | Apply your rules to existing transactions |
| POST | `/transactions/import` | Import a bank CSV into one of your accounts |
| POST | `/dev/mock-data` | Fill an account with fake transactions (development only) |
| GET | `/insights/spending-by-category` | Where your money went, compared with the previous period |
| GET | `/insights/monthly` | Income, expenses, net and savings rate per month |
| GET | `/health-score` | Your 0-100 financial health score with a breakdown |
| GET | `/health` | Liveness check |

A few behaviours worth knowing:

- Other users' resources return 404, not 403, so ids cannot be probed.
- Transaction amounts are signed (income positive, expenses negative). An account's balance is the sum of its transactions, computed in SQL.
- Deleting an account deletes its transactions.
- `is_income` on a transaction is derived from the sign of `amount` and cannot be set directly. Zero amounts are rejected, and amounts allow at most two decimal places.
- `GET /transactions` accepts `account_id`, `category_id`, `uncategorized`, `is_income`, `date_from`, `date_to` (inclusive), `min_amount`, `max_amount`, `q` (case-insensitive substring of the description), `sort_by` (`date`, `amount`, `created_at`), `order`, `limit` (1-200, default 50) and `offset`. The response is `{items, total, limit, offset}`; ties are ordered by id so pages are stable.
- Categories come in two kinds: global defaults seeded by a migration (read-only, visible to everyone) and your own, which can be nested under a default or one of your own. A category with subcategories cannot be deleted, and deleting one leaves its transactions uncategorized.

## Categorization rules

A rule maps a pattern to one of your categories. When you create a transaction without a category, your active rules are tried in order (highest `priority` first, then oldest first) and the first match sets the category.

| `pattern_type` | `pattern_value` | Matches |
| --- | --- | --- |
| `keyword` | `coffee` | Descriptions containing the text, ignoring case |
| `regex` | `^(uber|lyft)` | Descriptions where the expression is found, ignoring case |
| `amount` | `..-250`, `100..`, `10..20.50` | Signed amounts in an inclusive range; either end may be left out |

```bash
curl -X POST localhost:8000/api/v1/categorization-rules   -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json'   -d '{"category_id": 3, "pattern_type": "keyword", "pattern_value": "coffee", "priority": 10}'
```

Things to know:

- A category you set yourself is never changed by rules. Each transaction reports `category_source` as `manual`, `rule`, or `null` when uncategorized.
- Editing a transaction, or adding or changing rules, does not re-categorize anything by itself. Call `POST /transactions/categorize` to apply your rules to existing transactions. By default it only looks at uncategorized ones; pass `include_rule_assigned: true` to re-evaluate rule-assigned ones too, `dry_run: true` to preview, and `account_id`, `date_from` or `date_to` to narrow the scope.
- Regular expressions are limited to 200 characters and each match is cut off after 50 ms; a rule that times out is treated as not matching. Each user can have at most 100 rules, 20 of them regexes. Matching runs in a worker thread, and a bulk run stops after 10 seconds and reports `truncated: true`; since processed transactions are no longer uncategorized, running it again carries on where it stopped.

## Health score

`GET /api/v1/health-score` scores your finances from 0 to 100 for a period: the last 90 days by default, or `date_from` and `date_to` (at most 366 days), optionally for one `account_id`. The formula is deliberately simple and every point is explained in the response.

| Factor | Points | Full marks | Zero points |
| --- | --- | --- | --- |
| Savings rate: (income - expenses) / income | 70 | 20% or more | 0% or less |
| Discretionary share of expenses (Entertainment, Shopping, Restaurants) | 30 | 30% or less | 60% or more |

Between those limits points rise linearly. The label is `poor` (below 40), `fair` (below 60), `good` (below 80) or `excellent`.

- Anything in the `Savings & Transfers` category is left out of income and expenses and reported as `transfers`, so moving money between your own accounts does not distort the score.
- With no income in the period, or fewer than 5 transactions, the score is `null` with label `insufficient_data` and a `reason`.
- `data_quality` shows how many transactions were scored and what share of expenses is uncategorized, which tells you how much to trust the discretionary factor.
- Known limits: a refund counts as income, and amounts from accounts in different currencies are added together as they are.

## Insights

Two read-only reports over your own transactions. Both take an optional `account_id` and use the same money rules as the health score, so the numbers agree: positive amounts are income, negative amounts are expenses, and anything in `Savings & Transfers` counts as neither.

`GET /api/v1/insights/spending-by-category` covers the last 90 days by default (`date_from` and `date_to`, at most 366 days, not before 1900-01-01) and compares it with the preceding period of the same length. Each category reports its `total`, `share` of all spending, `transaction_count`, `previous_total` and `change_pct` (`null` when the previous total was zero). `group_by=parent` (default) rolls subcategories into their top-level category; `group_by=category` keeps them apart. Spending with no category appears as one row with a `null` id.

`GET /api/v1/insights/monthly?months=12` returns the last 1 to 24 calendar months, oldest first, including months with no activity: `income`, `expenses`, `net` and `savings_rate` (`null` when there was no income).

A refund is not netted against the category it came from, and accounts in different currencies are added together as they are.

## Importing a CSV

```bash
curl -X POST localhost:8000/api/v1/transactions/import   -H "Authorization: Bearer $TOKEN"   -F account_id=1 -F file=@statement.csv
```

The file needs a header row. Column names are matched case-insensitively:

| Field | Accepted headers |
| --- | --- |
| Date | `date`, `posted`, `posting date`, `transaction date` |
| Description | `description`, `memo`, `details`, `payee`, `narrative` |
| Amount | `amount`, or `debit` and `credit` (debits become negative) |

Commas, semicolons and tabs are detected as delimiters. Dates are `YYYY-MM-DD` unless you pass `date_format` (a Python `strptime` pattern such as `%m/%d/%Y`). Amounts may look like `1,234.56`, `(12.00)` or `$5.00`, with at most two decimals and never zero. Credit-card exports that list purchases as positive numbers need `invert_amounts=true`. Other columns are ignored.

Form fields besides `file` and `account_id`:

| Field | Default | Meaning |
| --- | --- | --- |
| `on_error` | `reject` | `reject` imports nothing if any row is invalid (HTTP 422 with the full report); `skip` imports the valid rows |
| `dry_run` | `false` | Validate and report without writing anything |
| `date_format` | ISO | See above |
| `invert_amounts` | `false` | Flip the sign of every amount |

The response lists `total_rows`, `imported`, `skipped_duplicates`, `categorized` and up to 100 row errors (with the line number in your file). Files are limited to 5 MB and 10,000 rows.

Importing is idempotent: a row is skipped while the account already holds an identical date, amount and description, so uploading the same file twice adds nothing, while two identical coffees on the same day in one file are both kept. New rows are categorized with your rules.

To try it without a bank statement, generate a sample file:

```bash
python -m app.utils.mock_data --rows 500 --seed 1 > sample.csv
```

With `ENVIRONMENT=development` (as in `.env.example`), `POST /api/v1/dev/mock-data` fills an account with fake transactions directly. The endpoint returns 404 in any other environment, and the setting defaults to `production`.

## Configuration

Settings come from environment variables or a `.env` file (see `.env.example`).

| Variable | Default | Meaning |
| --- | --- | --- |
| `SECRET_KEY` | none, required | Signs JWTs. At least 32 characters, or the app refuses to start |
| `DATABASE_URL` | local PostgreSQL on 5433 | Async SQLAlchemy URL (`postgresql+asyncpg://...`) |
| `ENVIRONMENT` | `production` | Set to `development` to enable the dev-only mock-data endpoint |
| `ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_DAYS` | 30, 7 | Token lifetimes |
| `BCRYPT_ROUNDS` | 12 | Password hashing cost |
| `CORS_ORIGINS` | localhost:3000 and :8000 | JSON list of allowed origins |
| `RATE_LIMIT_ENABLED` | `true` | Turn rate limiting off (for example in tests) |
| `RATE_LIMIT_PER_MINUTE` | 120 | Requests per client IP per minute for the API |
| `AUTH_RATE_LIMIT_PER_MINUTE` | 10 | Same, for login, register and refresh |
| `RATE_LIMIT_STORAGE_URL` | `async+memory://` | Use `async+redis://host:6379` to share counters between workers |
| `LOG_LEVEL` | `INFO` | Level for the `app.*` loggers |

## Operations

- **Errors** have one shape: `{"detail": ...}`, where `detail` is a message (or a list of field errors for a 422). Rate limit (429) and unexpected (500) responses add a `request_id`. A 500 never exposes internals; the traceback goes to the log under the same id.
- **Request IDs**: every response carries `X-Request-ID`. A client-supplied one (up to 64 letters, digits, `.`, `_`, `-`) is reused, which lets you follow a call through a proxy.
- **Access log**: one line per request with method, path, status, duration and id. Query strings, headers and bodies are never logged. Start uvicorn with `--no-access-log`, since its own access log includes query strings.
- **Rate limits** are fixed one-minute windows per client IP, and `/health` is exempt. A blocked request gets 429 with `Retry-After`. The default in-memory storage is per process; with several workers, or to survive restarts, point `RATE_LIMIT_STORAGE_URL` at Redis. Behind a reverse proxy, start uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy ip>`, otherwise every client looks like the proxy. Also set a request body size limit at the proxy, since the 5 MB import limit is enforced inside the app.

## Development

CI runs exactly these commands, so running them locally before you push avoids surprises:

```bash
ruff check .
black --check .
mypy
pytest            # fails below 85% coverage; warnings are treated as errors
```

Tests run against in-memory SQLite, so they need no database. The CI migrations job additionally runs `alembic upgrade head`, `alembic check` (fails when models and migrations drift apart), a full downgrade and a second upgrade against PostgreSQL 15.

Schema changes go through Alembic:

```bash
alembic revision --autogenerate -m "describe the change"
alembic upgrade head
alembic downgrade -1
```

Review autogenerated migrations by hand before committing them.

### Layout

```
app/
  main.py        application entry point and router wiring
  config.py      settings, read from the environment / .env
  database.py    async engine, session dependency, declarative Base
  api/           route handlers (v1/) and shared dependencies
  core/          security, exceptions, rule matching, health score formula,
                 rate limiting, request logging, upload size limit (all framework-light)
  services/      database-backed logic shared by routes (categorization, import, health score)
  utils/         pure helpers: CSV parser, mock data generator
  models/        SQLAlchemy models
  schemas/       Pydantic request and response models
alembic/         migrations
docker/          docker-compose for local PostgreSQL
tests/           pytest suite
```

## Roadmap

Everything in the status table is built and tested. Not started: budgets, recurring-transaction and duplicate detection, anomaly detection, cash-flow forecasting, and optionally bank connections through an open banking provider. The insights endpoints and the shared aggregation in `app/services/cashflow.py` are the intended base for the first three.

Known limits: a refund counts as income and is not netted against its category; accounts in different currencies are summed as-is; refresh tokens are stateless, so they cannot be revoked before they expire.

## License

MIT. See [LICENSE](LICENSE).
