# Persistence plan: from `var/` files to Postgres (Phase 1)

Status: proposal (2026-12-06). Goal: one database that several API workers and a worker process can share
safely, with versioned schema migrations, per-tenant isolation and backups, so the Trading Hub can run
for real sellers.

## 1. What exists today

| Store | File (under `STORE_DIR`, default `var/`) | Kind | Code | Notes |
|---|---|---|---|---|
| Commerce documents | `commerce/commerce.db` → `docs` | SQLite, one JSON-document table keyed (tenant, kind, id), 20 kinds | `commerce/store.py` | `list()` loads every document of a kind and filters in Python |
| Stock ledger | `commerce/commerce.db` → `stock_moves` | SQLite | `commerce/inventory.py` | Movements per warehouse |
| Channel data | `channels/channels.db` → `connections`, `orders`, `inventory`, `events` | SQLite | `channels/store.py` | Schema change done by hand (`ALTER TABLE` on start) |
| Channel credential key | `channels/vault.key` | Secret file | `channels/vault.py` | Generated if missing; must be backed up |
| S&OP audit ledger | `ledger.db` → `overrides`, `commits` | SQLite, insert-only (triggers), hash chain | `store/ledger.py` (+ `store/mongo_ledger.py`) | Two implementations |
| Workflow decision ledger | `decisions.db` → `decisions`, `outcomes` | SQLite, insert-only, hash chain | `workflows/ledger.py` | |
| Workflow definitions and runs | `workflows/` (one JSON file per version / run), `settings.json` | JSON files | `workflows/store.py`, `workflows/service.py` | |
| Cycle runs, chats, schedules, notifications, scenarios | `cycle_runs.json`, `assistant_messages.json`, `schedules.json`, `notifications.json`, `scenarios.json` | JSON files (or MongoDB when `MONGO_URL` is set) | `store/local.py`, `store/runs.py`, `store/ops.py` | Two implementations; in-process lock only |
| MCP servers and calls | `mcp_servers.json`, `mcp_calls.json` | JSON (or MongoDB) | `store/mcp.py` | |
| Agent proposals / actions | `proposals.json`, `cycle_agent_actions.json` | JSON | `agents/ops.py`, `orchestration/agent_actions.py` | |
| Users | `users.json` | JSON | `api/auth.py`, `api/users.py` | Created from the command line |
| API keys | `api_keys.json` | JSON (hashes) | `store/api_keys.py` | |
| Product switches | `hub/` | JSON per tenant | `hub/products.py` | |
| Overstock cover | `cover/<tenant>/quotes.jsonl`, policies, lots | JSON lines / JSON | `cover/store.py`, `policies.py`, `recovery.py` | Append-only quotes |
| BI write-back | `writeback.db` → `annotations`, `action_events` | SQLite | `bi/writeback.py` | |
| FinOps query log | `finops.db` → `query_log` | SQLite | `bi/finops.py` | |
| Narrative cache | `narratives.db` | SQLite | `narrative/narrator.py` | Cache, can be rebuilt |
| BI mart | `bi_mart.db` (28 MB) | SQLite, read-only, rebuilt by `export_mart` | `bi/` | Derived data |
| Demo channel state | `channels/.../state.json` | JSON | `channels/connectors/demo.py` | Demo only |
| S&OP inputs and artifacts | `data/data/*.parquet`, `reports/` | Parquet / CSV | `data/`, pipelines | Replaced by channel data in Phase 2 |

Problems this causes for a real deployment:

- **One process only.** JSON stores lock with `threading.RLock`; two API workers would overwrite each other's
  files. SQLite writes are serialised per file.
- **Three storage backends** (SQLite, JSON, MongoDB) and two implementations of several stores.
- **No migrations.** Only the BI mart rebuilds itself; `channels.db` patches its schema on start; JSON files
  have no versions.
- **About 20 files to back up**, plus a key file, with no consistent point-in-time copy.
- **Scale.** `CommerceStore.list()` reads every document of a kind for every request.

## 2. Target

- **PostgreSQL 16+** as the single operational database, `DATABASE_URL` to configure it.
- **SQLAlchemy Core** (SQL expressions, no ORM) with **psycopg 3**, and **Alembic** for migrations.
  Core keeps the existing store classes and their method signatures; only their insides change.
- **Postgres only** (decided 2026-12-06): tests, local runs and production all use Postgres. Local development
  starts it with `docker compose up -d db`; CI uses a Postgres service container. Tests isolate themselves with
  one schema per test.
- **Every table has `tenant_id`** (except global ones such as `tenants`). A `tenants` table is added.
  Row-level security can be switched on later without schema changes.
- **Ledgers stay insert-only and hash-chained:** Postgres triggers reject `UPDATE`/`DELETE`, and the
  application role gets no `UPDATE`/`DELETE` grant on those tables.
- **Concurrency:** the scheduler claims jobs with `SELECT … FOR UPDATE SKIP LOCKED` (or an advisory lock), so
  several API workers can run.
- **Secrets:** `CHANNEL_VAULT_KEY` comes from the environment in production; the key file stays a local-dev
  fallback.

Not moved (on purpose):

| Data | Why it stays |
|---|---|
| BI mart (`bi_mart.db`) | Derived, rebuilt by `export_mart`, read-only. Move to a Postgres `mart` schema in a later step if Superset or several readers need it. |
| Parquet inputs and `reports/` | S&OP pipeline inputs/artifacts; Phase 2 replaces them with channel data from the database. |
| `superset.db` | Superset's own metadata. |

## 3. Table design (summary)

- **Core:** `tenants`, `users`, `api_keys`, `hub_product_settings`.
- **Commerce:** `commerce_docs (tenant_id, kind, id, data JSONB, created_at, updated_at)` with a GIN index on
  `data`: a lift-and-shift of the current document table, so all commerce code keeps working.
  `stock_moves` as a real table. Hot kinds (items, purchase orders, customers) are promoted to real
  tables later, one at a time, when a query needs it.
- **Channels:** `channel_connections`, `channel_orders` (lines as JSONB), `channel_inventory`, `channel_events`.
- **Ledgers:** `sop_overrides`, `sop_commits`, `wf_decisions`, `wf_outcomes`: insert-only, hash chain.
- **Operations:** `cycle_runs`, `assistant_messages`, `schedules`, `notifications`, `scenarios`,
  `mcp_servers`, `mcp_calls`, `agent_proposals`, `agent_actions`.
- **Workflows:** `workflow_versions` (definition JSONB, never overwritten), `workflow_runs`, `workflow_settings`.
- **Cover:** `cover_quotes` (append-only), `cover_policies`, `cover_observations`, `cover_lots`, `cover_bids`.
- **BI and AI:** `bi_annotations`, `bi_action_events`, `finops_query_log`, `narrative_cache`.

## 4. Moving existing data

`python -m app.db.import_var <STORE_DIR>` reads every file in `var/` and writes it into the database:
idempotent (safe to run twice), tenant by tenant, ledgers in their original order. Afterwards it
re-verifies both hash chains and prints a count per table next to the source count. `var/` is left untouched.

## 5. Steps (each one a branch with green CI, merged separately)

| Step | Content | Done when |
|---|---|---|
| 1. Foundation ✓ | `app/db/` (engine, `DATABASE_URL`), Alembic, `docker-compose.yml` with Postgres, CI job with a Postgres service | Empty migration runs on Postgres in CI |
| 2. Core ✓ | tenants, users, API keys, product switches (migration 0002); start-up schema check; `python -m app.db.import_var` for these stores | Login and keys work from the database |
| 3. Commerce and channels | `commerce_docs`, `stock_moves`, channel tables; demo company runs on Postgres | All commerce/channel tests green on Postgres |
| 4. Ledgers | S&OP and workflow ledgers with triggers and grants | `audit/verify` passes; tests prove updates and deletes are refused |
| 5. Operations, workflows, cover | Remaining JSON stores; scheduler uses a database claim | Two API workers run the scheduler without double runs |
| 6. Cleanup | `import_var`, remove the MongoDB code and JSON stores, Dockerfile for API and frontend, backup notes | A fresh `docker compose up` starts the hub; existing `var/` imports cleanly |

## 6. Decisions (2026-12-06)

1. MongoDB support (the Emergent preview path) is removed once Postgres is in.
2. Postgres only; SQLite is not kept as an application backend (the read-only BI mart is not affected).
3. Commerce documents move as one JSONB table first; hot kinds are promoted to real tables later.
