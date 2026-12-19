# FrostWatch — Cold-Chain Operations Platform
<div style="position: fixed; top: 0; z-index: 1000; font-weight: bold; right: 100px; padding: 5px 10px; background-color: #f8f9fa; color: #d33; border-radius:0px 0px 5px 5px ; font-size: 0.9em;">
   I've used AI to curate this README.
</div>

## Quick Start

Run the entire stack (PostgreSQL, Redis, FastAPI, workers, React UI, migrations, and seed data) on **Windows, macOS, or Linux** with a single command (requires Docker + Python 3):

<div style=" color: #393; padding: 10px; border-radius: 5px; margin-bottom: 10px;">
   <strong>Note:</strong> If you are on Windows, ensure that your Docker Desktop is configured to use Linux containers and Docker is up.
</div>

```bash
python start.py
```

To also set up a local `backend/.venv` and `frontend/node_modules` on your host machine for running `pytest` or local builds:

```bash
python start.py --setup-local
```

*(On Windows, you can also run `start.bat`.)* Once complete, open `http://localhost:5173`.

---

FrostWatch is a cold-chain storage and refrigerated transportation monitoring prototype. It ingests authenticated device telemetry and health signals, queues events in Redis Streams for asynchronous processing, evaluates configurable data-driven rules, manages incident lifecycles and escalations, and provides a live operator UI.

---

## 1. Architecture Diagram

<img src="Architecture.webp" alt="FrostWatch Architecture Diagram" width="100%" />

---

## 2. Key Architectural Decisions, Trade-offs & Limitations

### Choices & Alternatives Considered
| Area | Choice | Alternative Considered | Rationale / Trade-off |
|---|---|---|---|
| **Backend** | FastAPI modular monolith + separate workers | Microservices | Preserves clean module boundaries (`api/`, `services/`, `workers/`, `infrastructure/`) without multi-service deployment overhead. |
| **Ingress** | HTTP REST (`/events`, `/events/batch`) | MQTT | Straightforward to authenticate, validate with Pydantic, batch, and test. Can be fronted by an MQTT bridge later. |
| **Queue** | Redis Streams (`XADD`, `XREADGROUP`, `XAUTOCLAIM`) | Kafka / RabbitMQ | Lightweight local setup with consumer groups, pending-message inspection, and crash recovery. Redis is **not** used as the permanent history store. |
| **Database** | PostgreSQL (`JSONB` + relational constraints) | Time-series DB | Enforces `device_events.event_id` uniqueness and `uq_incident_active_device_rule` partial unique index atomically alongside relational incident/audit tables. |
| **Rule Engine** | Data-driven JSON condition evaluator | Hardcoded Python / `eval()` | Allowlisted operators (`gt`, `lt`, `eq`, `gte`, `lte`, `ne`, `AND`/`OR`, `duration`, `sustained_threshold`, `rolling_count`) matched by `event_type` and scope—no arbitrary code execution. |
| **Live Updates** | WebSockets + Redis Pub/Sub + REST Snapshot | SSE / Polling | Bi-directional channel with exponential backoff + jitter on reconnect and authoritative REST snapshot refresh. |

### Reliability Guarantees & Explicit Limitations
- **Event deduplication:** Atomic Redis Lua idempotency (`SET NX EX` + `XADD`) handles fast retries and in-batch duplicates; PostgreSQL `UNIQUE (event_id)` (`ON CONFLICT DO NOTHING`) is the durable backstop if Redis keys expire.
- **At-least-once processing:** `event-worker` calls `XACK` **only after** the PostgreSQL transaction commits. Abandoned pending messages are reclaimed via `XAUTOCLAIM`; poison/max-retry messages move to `frostwatch:events:dlq`.
- **Single active incident invariant:** Enforced at the database level via partial unique index `uq_incident_active_device_rule` on `(device_id, rule_id) WHERE status IN ('open', 'acknowledged') AND rule_id IS NOT NULL`.
- **Out-of-order & buffered events:** Original `event_timestamp` and `sequence_number` are preserved separately from server `received_at`. Buffered historical events do **not** update `device.last_seen_at` or falsely mark an offline device online; only an authenticated `/heartbeat` restores liveness.
- **Notification isolation:** Notification delivery/retries run in `notification-worker` separately from incident creation; provider failures never roll back incidents.
- **Known limitations:**
  - Redis enqueue and PostgreSQL commit are not a single distributed transaction; Redis durability depends on AOF persistence (`--appendonly yes`).
  - WebSocket reconnect refreshes the authoritative REST snapshot rather than replaying every missed individual event.
  - Prototype authentication uses header-based device keys (`X-Device-Key` / `X-Device-Secret`) and demo operator selection (`X-Operator-Login`) rather than full OAuth2/mTLS.
  - External notification delivery uses an in-app status table and configurable failure stub (`NOTIFICATION_STUB_FAIL`).

---

## 3. Run Instructions

### Prerequisites
- Docker & Docker Compose
- Python 3.13+ (for local test execution)
- Node.js 20+ (for local frontend dev/build)

### Option A: Run with Docker Compose
1. Copy environment defaults (optional; `docker-compose.yml` reads `.env.example` by default):
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL, Redis, API, workers, and Frontend:
   ```bash
   docker compose up --build -d
   ```
3. Run database migrations and deterministic seed data (2 warehouses, 3 refrigerated trucks, 32 devices, 11 operators across 6 roles, and 12 initial rules):
   ```bash
   docker compose exec api alembic upgrade head
   docker compose exec api python -m app.seed
   ```
4. Access the application:
   - Frontend UI: `http://localhost:5173` (`/dashboard`, `/devices`, `/simulator`)
   - API Docs (Swagger): `http://localhost:8000/docs`
   - Health Checks: `http://localhost:8000/health/live` and `http://localhost:8000/health/ready`

### Option B: Run Tests Locally (with Docker Postgres & Redis running)
```bash
docker compose up -d postgres redis
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Note: host port for Docker Postgres is 5433 by default (.env.example)
DATABASE_URL=postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch alembic upgrade head
DATABASE_URL=postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch python -m app.seed
DATABASE_URL=postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch REDIS_URL=redis://localhost:6379/0 pytest
```

Frontend production build check:
```bash
cd frontend
npm install
npm run build
```

---

## 4. Demonstration Walkthrough (`/simulator` -> `/dashboard`)

1. Open `/devices` to inspect the 32 seeded devices across 2 warehouses and 3 trucks.
2. Open `/simulator`, select `TEMP-101`, set `temperature` to `11.5`, and click **Send Event**:
   - HTTP `202` acceptance appears immediately; `event-worker` persists the event and evaluates rules.
   - Click **Send Event** again with the same `event_id` to observe `DUPLICATE` detection.
   - Click **New Event ID** and send `12.0` to observe the existing active incident's `occurrence_count` increment without creating a duplicate incident.
3. Click **Send 500 Buffered Events** to observe bounded batch acceptance and asynchronous queue drain (`Stream Len` / `Pending` returning to `0`).
4. Click **Simulate Offline Timeout**, verify `TEMP-101` transitions `offline` and creates an offline incident, then click **Send Heartbeat / Reconnect** to restore `online` status and auto-resolve the offline incident.
5. Open `/dashboard` to view live WebSocket updates, acknowledge/resolve incidents, inspect evidence & audit trails (`/incidents/:id`), and manage rules.

---

## 5. Production Deployment, Monitoring & Scaling Notes

- **Deployment:** Serve `frontend/dist` from a CDN/static host; run stateless `api` containers behind a load balancer with TLS termination; run managed PostgreSQL (automated backups + read replicas) and managed Redis (AOF/RDB persistence); run `event-worker`, `notification-worker`, and `device_monitor` as independent worker deployments.
- **Scaling:**
  - `api` scales horizontally; Redis Pub/Sub (`frostwatch:live_updates`) already fans out WebSocket updates across multiple API instances.
  - `event-worker` scales horizontally within the `frostwatch-event-workers` Redis consumer group; PostgreSQL `ON CONFLICT` constraints keep concurrent rule/incident upserts safe.
- **Monitoring & Alerting:**
  - Probe `/health/live` (process) and `/health/ready` (Postgres + Redis).
  - Track Redis stream depth, consumer-group pending age, and DLQ length (`/api/v1/operations/queue`), plus failed/retrying notifications (`/api/v1/operations/notifications`) and structured JSON logs correlated by `X-Correlation-ID`.
