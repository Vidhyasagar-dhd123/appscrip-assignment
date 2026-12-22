# FrostWatch — Engineering Documentation

<div style="position: fixed; top: 0; z-index: 1000; font-weight: bold; right: 100px; padding: 5px 10px; background-color: #f8f9fa; color: #d33; border-radius:0px 0px 5px 5px ; font-size: 0.9em;">
   I've used AI to curate this markdown file.
</div>

This document provides the complete technical documentation for FrostWatch: **System Architecture**, **Data Flow Diagrams (DFD)**, **Architecture Notes & Trade-offs**, **Test Suite & Failure Scenarios**, and **Production Deployment, Monitoring & Scaling Notes**.

---

## 1. System Architecture Diagram

<img src="Architecture.webp" alt="FrostWatch Architecture Diagram" width="100%" />

---

## 2. Data Flow Diagrams (DFD)

### Level 0 — Context DFD
- **External Entities:** Cold-chain Devices / Simulator, Operators (6 roles).
- **System:** FrostWatch Platform (FastAPI + Workers + PostgreSQL + Redis).
- **Data In:** Authenticated telemetry events, bounded batches (up to 500), device heartbeats, operator commands (acknowledge, resolve, assign, rule CRUD, device registration).
- **Data Out:** HTTP `202` acceptance/duplicate/rejection receipts, role-scoped dashboard snapshots, live WebSocket updates, incident evidence & audit trails, notification delivery status.

### Level 1 — Telemetry Ingestion, Rule Evaluation & Incident DFD

<img src="event_sequence.png" alt="FrostWatch Architecture Diagram" width="100%" />

### Level 1 — Device Offline Detection & Buffered Reconnect DFD

<img src="offline_det.png" alt="FrostWatch Architecture Diagram" width="100%" />

---

## 3. Architecture Notes (Decisions, Alternatives & Trade-offs)

### Key Decisions & Alternatives Considered
1. **Modular Monolith + Separate Workers vs. Microservices**
   - *Choice:* One FastAPI codebase (`backend/app/`) with separate worker entrypoints (`event_worker.py`, `notification_worker.py`, `device_monitor.py`).
   - *Alternative:* Separate microservices per domain (Devices, Rules, Incidents, Notifications).
   - *Trade-off:* Retains clean service/repository boundaries and independent worker scaling without distributed RPC/deployment overhead.
2. **HTTP REST Ingress vs. MQTT**
   - *Choice:* Authenticated HTTP REST (`POST /api/v1/events`, `/events/batch`, `/heartbeat`).
   - *Alternative:* MQTT broker (Mosquitto/EMQX).
   - *Trade-off:* HTTP simplifies request validation, explicit `202`/`422`/`401` error reporting, and bounded 500-event batch responses. An MQTT-to-HTTP bridge can be added later without changing the worker or rule engine.
3. **Redis Streams vs. Kafka / RabbitMQ**
   - *Choice:* Redis Streams (`XADD`, `XREADGROUP`, `XAUTOCLAIM`) with AOF persistence (`--appendonly yes`).
   - *Alternative:* Apache Kafka or RabbitMQ.
   - *Trade-off:* Much lower local resource footprint while still providing consumer groups, pending-entry inspection, and crash reclaim. Redis is strictly a transient work queue; PostgreSQL is the system of record.
4. **Data-Driven JSONB Rule Engine vs. Hardcoded Python / `eval()`**
   - *Choice:* Rules are stored as validated JSONB (`condition`, `scope`, `actions`, `version`, `is_system`) and evaluated by an allowlisted interpreter (`gt`, `lt`, `eq`, `gte`, `lte`, `ne`, `AND`/`OR`, `threshold`, `range_outside`, `event_match`, `duration`, `sustained_threshold`, `rolling_count`).
   - *Alternative:* Hardcoded Python `if/else` per rule or dynamic `eval()`.
   - *Trade-off:* Operators can create/edit/enable/disable rules safely at runtime without code deploys or code-injection risk, while `rule_version` on `incidents` preserves auditability.
5. **PostgreSQL Partial Unique Index for Alert-Storm Prevention**
   - *Choice:* `CREATE UNIQUE INDEX uq_incident_active_device_rule ON incidents (device_id, rule_id) WHERE status IN ('open', 'acknowledged') AND rule_id IS NOT NULL`.
   - *Alternative:* Application-level `SELECT` before `INSERT`.
   - *Trade-off:* Application-only checks race under concurrent workers. Database-level `ON CONFLICT DO UPDATE` guarantees at most one active incident per `(device_id, rule_id)` while allowing historical `resolved` incidents to coexist.
6. **RBAC & Role-Scoped Visibility**
   - *Choice:* 11 operators mapped across 6 roles (`operations_manager`, `system_administrator`, `warehouse_operator`, `fleet_dispatcher`, `maintenance_technician`, `quality_compliance_officer`). Incidents route by context to a responsible role and resolve a concrete operator in `notifications.recipient`.
   - *Trade-off:* Prototype uses `X-Operator-Login` header selection instead of full OAuth2/JWT so evaluators can switch roles immediately in the UI.
7. **WebSocket + REST Snapshot vs. Gap-Free Event Replay**
   - *Choice:* Redis Pub/Sub fans out live updates to `WS /ws/operations`; on disconnect, the client keeps last-known data visible with a stale indicator, reconnects with exponential backoff + jitter, and refreshes `GET /api/v1/dashboard/snapshot`.
   - *Trade-off:* Simpler and more reliable than maintaining per-client event cursors, at the cost of not replaying every individual missed transient frame after a disconnect.

### Explicit Reliability Guarantees & Limitations
- **Guarantees:** Event ID deduplication (Redis Lua + PostgreSQL unique constraint); commit-before-`XACK` at-least-once processing; abandoned message reclaim via `XAUTOCLAIM`; dead-letter queue (`frostwatch:events:dlq`); single active incident per `(device_id, rule_id)`; buffered historical events do not falsify liveness; notification failures do not roll back incidents.
- **Limitations:** Redis enqueue and PostgreSQL commit are not a single distributed ACID transaction; device clocks are preserved in `event_timestamp` but not trusted for liveness; external notification delivery uses an in-app table and configurable failure stub (`NOTIFICATION_STUB_FAIL`); local Compose is single-node (not HA).

---

## 4. Tests (Normal Behavior & Failure Scenarios)

The backend test suite (`backend/tests/`, **28 tests**) runs against live PostgreSQL and Redis instances to verify real constraints, stream semantics, and failure recovery:

| Test File | Tests | Scenarios Covered |
|---|---|---|
| `tests/test_health.py` | 4 | `/health/live`, `/health/ready` (`200 OK` when healthy, `503` degraded when Postgres or Redis is down). |
| `tests/test_models_and_seed.py` | 3 | Deterministic idempotent seeding (2 warehouses, 3 trucks, 32 devices, 11 operators/6 roles, 12 rules), `device_events.event_id` uniqueness, `uq_incident_active_device_rule` partial unique index. |
| `tests/test_devices_api.py` | 3 | `GET /api/v1/locations`, `GET /api/v1/devices` filtering, `GET /api/v1/devices/{id}` by UUID/key and `404`. |
| `tests/test_device_management_and_auth.py` | 3 | `GET /api/v1/operators`, `system_administrator`-only device registration/update (`401`/`403`/`201`), one-time secret, audit logs, and `authenticate_device` credential checks. |
| `tests/test_ingestion_api.py` | 4 | Single event ingestion & duplicate `event_id` idempotency, `401`/`422` rejections for unknown types/malformed payloads/device mismatch, mixed batch outcomes (`accepted`/`duplicate`/`rejected`), `413` on >500 items, event history query. |
| `tests/test_event_worker.py` | 4 | End-to-end stream-to-Postgres persistence + outbox, replay safety after commit-before-ack, abandoned consumer `XAUTOCLAIM` recovery, 500-event buffered batch drain, malformed JSON DLQ routing. |
| `tests/test_rules_and_incidents.py` | 3 | Rules CRUD + allowlisted operator validation + version increment, incident deduplication (`occurrence_count == 2` on 1 active incident), acknowledge/resolve/invalid-transition `409`, 5-minute critical escalation to `operations_manager`, stateful `duration` and `rolling_count` rules. |
| `tests/test_device_health_and_reconnect.py` | 1 | Idempotent offline detection (`scan_offline_devices`), buffered historical event timestamp preservation without false online transition, authenticated heartbeat reconnect + offline incident resolution. |
| `tests/test_dashboard_ws_and_notifications.py` | 3 | Role-scoped `GET /api/v1/dashboard/snapshot`, notification delivery + simulated provider failure retry (`retrying` -> `failed`) isolated from incidents, WebSocket unknown-operator rejection. |

### Running Tests
```bash
# Start Postgres & Redis
docker compose up -d postgres redis

# Run all 28 backend tests
cd backend
DATABASE_URL=postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch \
REDIS_URL=redis://localhost:6379/0 \
.venv/Scripts/python -m pytest   # Linux/macOS: .venv/bin/python -m pytest

# Verify frontend TypeScript & production bundle
cd ../frontend
npm run build
```

---

## 5. Production Deployment, Monitoring & Scaling Notes

### Production Deployment Topology
- **Frontend:** Build static assets (`npm run build`) and serve `frontend/dist` from a CDN / object storage (CloudFront, Cloudflare, Nginx) with HTTPS.
- **API (`api`):** Run multiple stateless FastAPI/Uvicorn containers behind a load balancer with TLS termination and WebSocket upgrade support.
- **Workers:** Run `event-worker`, `notification-worker`, and `device-monitor` as independent container services/deployments (separate from `api` so bursty queue drains never starve HTTP latency).
- **Databases:**
  - Managed PostgreSQL (e.g., RDS / Cloud SQL) with automated daily snapshots, point-in-time recovery (PITR), and a read replica for heavy reporting queries.
  - Managed Redis (e.g., ElastiCache / Memorystore) with AOF persistence enabled for `frostwatch:events` and Pub/Sub fan-out.
- **Security Hardening:** Replace prototype `X-Operator-Login` header with OIDC/JWT + RBAC claims; store device credentials with per-secret salts or mTLS client certificates; inject secrets via a secrets manager rather than `.env` files.

### Scaling Strategy
- **API Tier:** Horizontally scalable; Redis Pub/Sub (`frostwatch:live_updates`) broadcasts live updates across all API instances to connected WebSocket clients.
- **Ingestion & Worker Tier:** Horizontally scale `event-worker` replicas inside the `frostwatch-event-workers` Redis consumer group. PostgreSQL `ON CONFLICT` constraints ensure concurrent workers remain safe against duplicate events and duplicate active incidents.
- **Database Tier:** Partition `device_events` by `received_at` (monthly/weekly) and archive/prune old telemetry per compliance retention policy while keeping active `incidents` and `audit_logs` indexed.

### Monitoring & Alerting
- **Health Probes:** `/health/live` for container liveness; `/health/ready` for load-balancer readiness (verifies PostgreSQL `SELECT 1` and Redis `PING`).
- **Queue & Worker Metrics (`/api/v1/operations/queue`):** Alert on growing `stream_length`, high `pending_count` (indicates worker crash/lag), or `dlq_length > 0` (malformed/failing events).
- **Notification Visibility (`/api/v1/operations/notifications`):** Alert on `status = 'failed'` or rising `attempts` so external provider outages are caught without losing incidents.
- **Structured Logs:** JSON logs include `correlation_id` (`X-Correlation-ID`), `stream_id`, `event_id`, and `incident_id` for end-to-end request-to-incident tracing.

---

## 6. 15-Minute Free Cloud Deployment Guide

FrostWatch is ready to deploy on free tiers with two built-in cloud adaptations:
1. **`DATABASE_URL` auto-normalization** ([config.py](file:///c:/Coding%20Files/files/New%20folder/appscrip-assignment/backend/app/core/config.py)): Automatically converts `postgres://` or `postgresql://` (and `sslmode=require`) from Render/Neon/Supabase into `postgresql+asyncpg://`.
2. **Embedded Workers Mode (`RUN_EMBEDDED_WORKERS=true`)** ([main.py](file:///c:/Coding%20Files/files/New%20folder/appscrip-assignment/backend/app/main.py)): Runs `event-worker`, `notification-worker`, and `device-monitor` as background tasks inside a single free-tier API container when separate worker containers aren't available.

### Option A: Render 1-Click Blueprint (~10 minutes, $0)
1. Push this repository to GitHub/GitLab.
2. In [Render](https://dashboard.render.com/), click **New +** -> **Blueprint** and select your repo (it reads [render.yaml](file:///c:/Coding%20Files/files/New%20folder/appscrip-assignment/render.yaml)).
3. Render provisions `frostwatch-db` (free Postgres), `frostwatch-redis` (free Key Value/Redis), `frostwatch-api` (runs `alembic upgrade head && python -m app.seed` at container startup via `dockerCommand`), and `frostwatch-frontend` (Static Site with SPA rewrite).
4. Once `frostwatch-api` is live, copy its URL (e.g., `https://frostwatch-api-xxxx.onrender.com`), update `VITE_API_BASE_URL` and `VITE_WS_URL` (`wss://...`) on `frostwatch-frontend` if Render added a random suffix, and trigger a manual static site redeploy.

### Option B: Vercel (Frontend) + Render (API) + Neon (Postgres) + Upstash (Redis) (~15 minutes, $0)
1. **Postgres (Neon):** Create a free project on [neon.tech](https://neon.tech) and copy the connection string (`postgresql://...`).
2. **Redis (Upstash):** Create a free Redis database on [upstash.com](https://upstash.com) and copy the `rediss://...` URL.
3. **Backend (Render Free Web Service):**
   - Connect your repo, set **Root Directory** to `backend`, **Runtime** to `Docker` (or `Python 3` with `pip install -r requirements.txt` and start command `alembic upgrade head && python -m app.seed && uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
   - Set env vars: `DATABASE_URL=<neon-url>`, `REDIS_URL=<upstash-url>`, `RUN_EMBEDDED_WORKERS=true`, `CORS_ORIGINS=https://<your-vercel-app>.vercel.app`.
4. **Frontend (Vercel):**
   - Import the repo on [vercel.com](https://vercel.com), set **Root Directory** to `frontend` ([vercel.json](file:///c:/Coding%20Files/files/New%20folder/appscrip-assignment/frontend/vercel.json) handles SPA routing).
   - Set env vars: `VITE_API_BASE_URL=https://<your-render-api>.onrender.com` and `VITE_WS_URL=wss://<your-render-api>.onrender.com/ws/operations`.
   - Deploy and open `/devices`, `/dashboard`, and `/simulator`.

