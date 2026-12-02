# Monevo Wallet

A wallet service built with Python 3.14, FastAPI, SQLite, and React with TypeScript. Create accounts, deposit funds, transfer between accounts, and read balances. The API and database use integer paise. The UI formats INR for display, so 12550 paise appears as ₹125.50.

## Quick start with Docker

Install Git and Docker with the Compose plugin, then start Docker. Clone the repository and run this command from the project root.

```sh
git clone https://github.com/vaibhavvikas/monevo-wallet.git
cd monevo-wallet
docker volume create monevo-data && docker compose up --build --detach --wait
```

| What to open | Local URL |
| --- | --- |
| Wallet UI | [http://localhost:8000/](http://localhost:8000/) |
| FastAPI documentation | [http://localhost:8000/docs](http://localhost:8000/docs) |
| API base URL | `http://localhost:8000` |

Docker builds the frontend and backend and starts them together. Compose binds host port `8000` on loopback and forwards it to container port `8000`. If host port `8000` is occupied, run this from the project root and open [http://localhost:8080/](http://localhost:8080/).

```sh
docker volume create monevo-data && WALLET_PORT=8080 docker compose up --build --detach --wait
```

Use the same build-and-run command after pulling updates. Docker reuses the external `monevo-data` volume, mounted at `/data`, so SQLite balances and idempotency records survive container replacement. Stop the app with `docker compose down`. The volume is preserved.

## Screenshots

### Account setup

![First-time wallet screen with a Create account button](docs/screenshots/onboarding.png)

### Wallet balance

![Account selector, an INR balance of ₹1,250.50, and a deposit confirmation](docs/screenshots/wallet-balance.png)

### Transfer funds

![Transfer form with a destination account selected and ₹250.00 entered](docs/screenshots/transfer.png)

## Run locally without Docker

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 24. From the repository root, run the following commands.

```sh
uv python install
uv sync --locked --extra test
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked python -m wallet.migrate
uv run --locked uvicorn wallet.api:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/ for the wallet and http://127.0.0.1:8000/docs for the API reference. For frontend development, run `npm --prefix frontend run dev` in a second terminal and open the URL printed by Vite. Vite proxies API requests to FastAPI.

## API

| Method | Endpoint | Request and result |
| --- | --- | --- |
| POST | `/accounts` | Create an account with a zero balance. Returns 201 with its ID and balance. |
| POST | `/accounts/{account_id}/deposits` | Supply a positive integer `amount_paise`. Returns 200 with the updated balance. |
| POST | `/transfers` | Supply `from_account_id`, `to_account_id`, and `amount_paise`. Returns 201 with a transfer ID and both resulting balances. |
| GET | `/accounts/{account_id}/balance` | Returns 200 with the account ID and `balance_paise`. |

For example, deposit ₹125.50 using this command, replacing the account ID.

```sh
curl -X POST "http://127.0.0.1:8000/accounts/<account-id>/deposits" \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: example-deposit-1' \
  -d '{"amount_paise":12550}'
```

Missing accounts return 404, malformed input returns 422, and financial conflicts such as insufficient funds or overflow return 409. A busy database returns 503 with a retry hint. Domain errors have a stable `code` and a readable `message`.

## Architecture and correctness

- `backend/wallet/domain.py` defines the `Account` object and protects balance rules.
- `backend/wallet/service.py` coordinates operations through a repository protocol and an injected transaction factory.
- `backend/wallet/storage.py` implements the repository and SQLite unit of work. Deposits and transfers use `BEGIN IMMEDIATE` before reading balances to serialize writers. The balance updates, operation record, and idempotency response commit together. Write connections enforce foreign keys and use `synchronous=FULL` with WAL.
- `backend/wallet/api.py` validates requests, maps domain errors, and serves the built UI. `frontend/` holds the Vite and React source.

Every POST requires a nonblank `Idempotency-Key` of up to 128 characters. Missing or invalid keys return HTTP 422 before any database write. Balance reads do not require a key. Generate one key per intended operation and reuse it on retries. The key is scoped to the operation and, for deposits, to the target account. The service stores the request and successful response in the same transaction as the mutation. An identical request replays that result. A different payload with the same scoped key returns 409. A refused or rolled-back operation leaves the key available. The UI keeps account IDs and any pending retry in the browser session.

Successful deposits and transfers are recorded in separate SQLite tables with their amount in paise and a UTC creation timestamp. Retrying a successful request returns the original result without adding another record. The API currently exposes balances and write operations.

## Database migrations

Versioned SQL lives in `backend/wallet/migrations/`. Run `uv run --locked python -m wallet.migrate` before starting FastAPI. Set the same `WALLET_DB_PATH` for both commands if you override the default location. The migration runner tracks applied versions with SQLite's `PRAGMA user_version` and verifies existing unversioned wallet databases before adopting them. Future migrations run in order in a transaction. FastAPI checks the version on startup.

Docker runs the migration command before launching FastAPI. Back up the persistent database before deploying schema changes.

## Tests

Run `uv run --locked pytest`. HTTP integration tests use a temporary SQLite file and cover successful and refused transfers, atomic rollback, concurrent transfers, duplicate requests, and app restart persistence. To try the browser flow, create two accounts, deposit ₹10.00, transfer ₹3.00, and verify ₹7.00 and ₹3.00. Attempt an overdraft and verify the error and both balances.

## Deployment

The container listens on port `8000`. On a Docker host, route public HTTPS traffic to that port and mount persistent storage at `/data`. The default container database path is `/data/wallet.sqlite3`. For a local run without Docker, the default is `wallet-data/wallet.sqlite3`.

The public deployment is pending. See [the Oracle Cloud deployment guide](docs/deployment.md) for account requirements, persistent storage, HTTPS, and release verification.
