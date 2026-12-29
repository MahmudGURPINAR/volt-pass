> **Language:** English | [Türkçe](README.tr.md)

# VOLT PASS

[![CI](https://github.com/MahmudGURPINAR/volt-pass/actions/workflows/ci.yml/badge.svg)](https://github.com/MahmudGURPINAR/volt-pass/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-171717.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)
[![React 19 + TypeScript](https://img.shields.io/badge/React-19%20%2B%20TypeScript-0A0A0A.svg)](frontend/package.json)

**VOLT PASS** is a real-time event ticketing, atomic seat-locking, and cryptographic QR gate-verification platform built with **FastAPI**, **SQLite (WAL + `BEGIN IMMEDIATE`)**, **Server-Sent Events (SSE)**, and **React + TypeScript + Tailwind CSS**.

It focuses on the hard systems engineering guarantees behind live ticket sales: zero double-booking under parallel contention, idempotent checkout handling, HMAC-SHA256 signed vector QR tickets, anti-replay gate check-in, and zero-reload multi-tab seat synchronization.

---

## Visual Showcase

### 1. Events & Interactive Seat Map (Dark Theme)
Atomic multi-seat locking (up to 4 seats per cart), live server-UTC countdown timer, `120s / 15s` lock TTL switcher, custom event creation, and 4-scenario checkout drawer.

![VOLT PASS Events and Seat Map](docs/images/events-seat-map.png)

### 2. Digital Passes & Scannable SVG QR
High-contrast white digital passes with `#DDFC1A` accent stripe, real `segno`-generated SVG QR codes, one-click SVG download, gate handoff, and atomic cancel/refund that reopens the seat live.

![VOLT PASS Digital Tickets](docs/images/digital-tickets.png)

### 3. Gate Control Terminal (4-Scenario Verification)
Passive-safe webcam QR scanner (`jsQR`), desktop quick-test controls (`Select Issued Ticket`, `Paste QR Payload`, `Try Forged Signature`), clear verification status card, and live audit log.

![VOLT PASS Gate Control Terminal](docs/images/gate-terminal.png)

### 4. Operations & 20-Way Concurrency Lab
Live occupancy, revenue (TL), and check-in metrics, full state-transition log, Demo Reset, and a live 20-request parallel HTTP stress test proving **exactly `1 × 201 Created` + `19 × 409 Conflict`**.

![VOLT PASS Operations and Concurrency Lab](docs/images/operations-concurrency-lab.png)

### 5. Single-Click Light Theme
60/30/10 monochrome design architecture with crisp 1px borders and accessible light/dark contrast.

![VOLT PASS Light Theme](docs/images/events-light-theme.png)

---

## Core Engineering Highlights

- **Atomic Multi-Seat TTL Locking (`SQLite WAL + BEGIN IMMEDIATE`):** Up to 4 seats can be locked together per cart anchored to server UTC time. Under 20 simultaneous lock requests for the same seat, strictly one succeeds (`201 Created`) and 19 fail atomically (`409 Conflict`). Partial multi-seat conflicts roll back cleanly.
- **Dual Lock Expiry Cleanup:** Expired locks (`120s` Normal or `15s` Fast Test) are reclaimed both on-demand during reads/writes and continuously by a background lifespan worker.
- **Idempotent 4-Scenario Checkout (`Idempotency-Key`):** Simulates `SUCCESS`, `INSUFFICIENT_FUNDS`, `TIMEOUT`, and `USER_CANCELLED`. Repeating any request with the same `Idempotency-Key` returns the exact original result without issuing duplicate tickets; failed or cancelled payments immediately release locked seats.
- **HMAC-SHA256 Signed SVG QR & Anti-Replay Gate:** Every sold seat receives a unique ticket code (e.g. `QR-4664-TR`), constant-time verified HMAC-SHA256 payload (`VP1|<code>|<event_id>|<seat_code>|<sig>`), and pure-Python vector SVG QR (`segno`). Gate verification atomically distinguishes `VALID`, `ALREADY_USED` (with previous check-in timestamp), `INVALID_SIGNATURE`, and `CANCELLED`, logging every attempt.
- **Real-Time Multi-Tab Sync (SSE):** Lock, expiry, sale, cancellation, check-in, event CRUD, TTL changes, and demo resets broadcast live over `GET /api/stream` without page refreshes.
- **Clean Initial State (Zero Fake Sales):** Starts with 0 orders/tickets and 3 empty sample venues (Concert 70 seats, Tech Summit 60 seats, Theater 80 seats) priced in TL across VIP, Standard, and Balcony tiers.

---

## Tech Stack & Project Structure

| Layer | Technology | Default Port |
|---|---|---|
| **Backend** | Python 3.12+, FastAPI, Uvicorn, SQLite (`WAL` + `BEGIN IMMEDIATE`), Pydantic v2, `segno` | `8020` |
| **Frontend** | React 19, Vite 6, TypeScript 5, Tailwind CSS v4, `lucide-react`, `jsqr` | `5175` |
| **Quality & CI** | Pytest (isolated `tmp_path` + concurrency), Ruff, Bandit, `tsc --noEmit`, Vite build | GitHub Actions |

```text
volt-pass/
├── backend/
│   ├── config.py          # Relative paths, ports, TTL constants, signing key loader
│   ├── database.py        # SQLite WAL + BEGIN IMMEDIATE schema, 3 empty seed events, reset
│   ├── schemas.py         # Pydantic v2 request/response models
│   ├── main.py            # FastAPI app factory, CORS, lifespan expiry worker & SSE shutdown
│   ├── routes/            # events, locks, checkout, gate, stream (SSE)
│   └── services/          # locks, qr (HMAC + segno SVG), checkout, gate, sse broadcaster
├── frontend/
│   ├── public/favicon.svg # Theme-adaptive VOLT PASS vector icon
│   └── src/
│       ├── api.ts         # Typed REST client, SSE subscription, 20-way race probe
│       ├── types.ts       # Shared TypeScript API contracts
│       ├── components/    # Header, SeatGrid, CartDrawer, CreateEventModal, TicketCard, WebcamQrScanner
│       └── pages/         # EventsPage, TicketsPage, GatePage, OpsPage
├── tests/                 # Isolated database, events, locks/concurrency, checkout, gate/SSE suites
├── docs/images/           # Real UI screenshots
├── Dockerfile             # Multi-stage non-root (appuser) Node + Python 3.12 container
├── docker-compose.yml     # Single-origin port 8020 deployment with persistent /app/data volume
├── .dockerignore          # Clean container build context
├── Baslat.bat             # Portable Windows one-click launcher
├── requirements.txt       # Runtime Python dependencies
├── pyproject.toml         # Ruff & Pytest configuration
└── .github/workflows/ci.yml
```

---

## API Overview

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Health status, SQLite journal mode, event count, active lock TTL |
| `GET /api/settings` · `PATCH /api/settings/lock-ttl` | Read or toggle lock duration (`120` or `15` seconds) |
| `GET / POST / DELETE /api/events` · `GET /api/events/{id}` | Manage events and live seat grids |
| `POST /api/locks` · `DELETE /api/locks/{lock_token}` | Atomically lock up to 4 seats (`201` / `409`) or release seats |
| `POST /api/checkout` | `Idempotency-Key` guarded 4-scenario checkout |
| `GET /api/tickets` · `GET /api/tickets/{code}/qr.svg` · `POST /api/tickets/{code}/cancel` | List tickets, download vector SVG QR, cancel/refund & reopen seat |
| `POST /api/gate/verify` · `GET /api/gate/logs` | 4-scenario atomic gate verification & audit log |
| `GET /api/operations/metrics` · `GET /api/operations/transitions` · `POST /api/demo/reset` | Live metrics, state-transition history, and full demo reset |
| `GET /api/stream` | Server-Sent Events stream for real-time updates |

---

## Quick Start

### Option 1 — Docker Compose (Recommended Cross-Platform)
Build and launch the multi-stage non-root container ([Dockerfile](Dockerfile), [docker-compose.yml](docker-compose.yml)) serving both the compiled React SPA and FastAPI API on a single origin (`http://localhost:8020`) with persistent SQLite storage at `/app/data`:

```bash
docker compose up --build
```

### Option 2 — One-Click Windows Launcher
Double-click [Baslat.bat](Baslat.bat) (or run `.\Baslat.bat` from the repository root). It uses relative paths only, prepares `.venv` and `frontend/node_modules` if needed, starts the Backend (`8020`) and Frontend (`5175`), and opens `http://127.0.0.1:5175`.

### Option 3 — Manual Setup (Development)

**Backend (`http://127.0.0.1:8020`):**
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8020
```

**Frontend (`http://127.0.0.1:5175`):**
```bash
cd frontend
npm install
npm run dev
```

**Environment Variables:**
- `VOLT_PASS_SIGNING_KEY` — HMAC-SHA256 secret for QR ticket signing and verification
- `VOLT_PASS_ENV` — Runtime mode (`development` by default; set to `production` to fail-closed if `VOLT_PASS_SIGNING_KEY` is missing)
- `VOLT_PASS_ADMIN_KEY` — Optional shared secret protecting `DELETE /api/events/{id}` and `POST /api/demo/reset` via the `X-Admin-Key` header
- `VOLT_PASS_DB_PATH` — Custom SQLite database path (default: `data/volt_pass.db`)
- `VOLT_PASS_SIGNING_KEY_PATH` — Local development signing key file path (default: `data/.signing_key`)
- `VOLT_PASS_STATIC_DIR` — Optional compiled frontend directory served by FastAPI (auto-detects `static/` or `frontend/dist/`)
- `VITE_API_BASE` — Backend base URL override for frontend requests (defaults to `http://127.0.0.1:8020` in Vite dev and same-origin `""` in production builds)

---

## Local Demo Scope & Security Boundary

VOLT PASS is built as a single-node local and containerized engineering demo showcasing atomic SQLite concurrency, idempotent checkout, and HMAC-signed QR verification. It does not include end-user accounts, real payment gateways, or multi-node state replication.

- **QR Signing Key (`VOLT_PASS_SIGNING_KEY` & `VOLT_PASS_ENV`):** When `VOLT_PASS_SIGNING_KEY` is provided, it is used directly. If omitted under `VOLT_PASS_ENV=production`, startup/signing fails closed with a `RuntimeError`. In local `development` mode, a random 256-bit key is generated once and persisted at `data/.signing_key` (`0600` on POSIX) with a warning log.
- **Optional Admin Guard (`VOLT_PASS_ADMIN_KEY`):** Destructive endpoints (`DELETE /api/events/{id}` and `POST /api/demo/reset`) remain open when `VOLT_PASS_ADMIN_KEY` is unset for seamless local demos. When set, callers must send a matching `X-Admin-Key` header (verified with `secrets.compare_digest`), otherwise the API returns `403 Forbidden`.
- **Hardened Boundaries:** Explicit CORS allow-list (`GET, POST, PATCH, DELETE, OPTIONS` and `Content-Type, Idempotency-Key, X-Admin-Key`), SHA-256 `Idempotency-Key` request payload binding (`409 Conflict` on mismatch), session-capped seat lock expiry (prevents infinite hoarding), and non-root container execution (`appuser`). Production internet-facing deployments should add TLS termination, user authentication, and a client-server database/pub-sub stack.

---

## Verification & Quality Checks

```bash
# Backend lint, security scan, and isolated test suite
ruff check .
bandit -r backend
pytest -v

# Frontend typecheck and production build
cd frontend
npm run typecheck
npm run build
```

All checks run automatically on every push and pull request via [ci.yml](.github/workflows/ci.yml).

---

## License

Licensed under the [MIT License](LICENSE) — Copyright (c) 2026 Mahmud Gürpınar.
