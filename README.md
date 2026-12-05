<div align="center">
  <img src=".github/banner.png" alt="Group Fundraising Service" width="100%"/>
</div>

# Group Fundraising Service

[![CI](https://github.com/FrostWillmott/fund_raising/actions/workflows/ci.yml/badge.svg)](https://github.com/FrostWillmott/fund_raising/actions/workflows/ci.yml)
[![Coverage](https://raw.githubusercontent.com/FrostWillmott/fund_raising/main/.github/badges/coverage.svg)](https://github.com/FrostWillmott/fund_raising/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.13-blue?logo=python&logoColor=white)](https://www.python.org/)
[![Django](https://img.shields.io/badge/django-5.2-092E20?logo=django&logoColor=white)](https://www.djangoproject.com/)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://github.com/pre-commit/pre-commit)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Docker](https://img.shields.io/badge/docker-ready-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)

A test assignment (2025), reworked 2026: a REST API for group fundraising with JWT authentication,
image processing, cache invalidation, and asynchronous email notifications.
The project focuses on practical backend concerns: transactional safety,
permissions, query optimization, and maintainable environment-based settings.

**How this was built.** The original spec is the test assignment; the 2026 rework plan, design decisions
and acceptance criteria are mine; implementation with Claude Code, every change reviewed by hand before commit.
The agent configuration lives in [developer-os](https://github.com/FrostWillmott/developer-os).

## What's inside

**Core stack:** Django 5.2, Django REST Framework, MySQL, Redis, Celery

**Features:**
- JWT authentication via djoser + simplejwt (not mentioned in the spec)
- Separate dev/prod settings with environment-specific email, DB, and debug config
- Service layer (`collects/services.py`, `payments/services.py`): creation
  lifecycle — transaction, forced payment status, atomic `collected_amount`
  increment via `F()` expressions, post-commit email and cache invalidation —
  lives in one place per domain
- Domain validation where money moves: positive amounts only, no donations
  to inactive or expired collects, `end_date` must be after `start_date`
- Race-safe `transaction_id` uniqueness: serializer check for a clear error
  message, plus `IntegrityError` → 400 for concurrent duplicates
- Collect list/detail responses cached for 60 s with working invalidation:
  `cache_page(key_prefix=...)` puts a matchable literal into the cache key,
  `delete_pattern` removes it on every write; a Redis outage degrades to
  uncached responses instead of 500s (`IGNORE_EXCEPTIONS`)
- Payments are private to the payer: list/retrieve are payer-scoped and not
  shared-cached
- A collect with payment history cannot be deleted — friendly 400 at the API
  layer, `on_delete=PROTECT` as the DB-level backstop
- Celery email tasks with bounded retries (`autoretry_for` + exponential
  backoff, max 3 attempts); a broker outage after commit is logged, not
  turned into a 500
- Cover image processing: auto-resize to 1200×800, JPEG optimization, format
  validation, 2MB size limit, auto-cleanup of old files on update
- DB index on `(collect, status)` for payment queries
- Pagination with configurable `page_size`
- Realistic seed data: Faker with `ru_RU` locale, occasion-specific title/
  description templates, weighted payment amount distribution, batch inserts
- Poetry for dependency management, mypy + django-stubs for type checking,
  ruff for linting
- MailHog with MongoDB backend for email testing in dev

## Quick start

Prerequisites: Docker and Docker Compose.
```bash
git clone https://github.com/FrostWillmott/fund_raising.git
cd fund_raising
cp .env.example .env
docker compose up --build
```

| Service | URL |
|---|---|
| API | http://localhost:8000/api/v1/ |
| Swagger UI | http://localhost:8000/docs/ |
| MailHog | http://localhost:8025/ |

## Production deployment

The production Compose stack is intended for one Docker host. It runs migrations
and collects static files before starting Gunicorn, Celery, or Nginx. MySQL and
Redis are not published on host ports; only the internal Nginx listener is
bound to loopback. Terminate public HTTPS at a trusted host-level reverse proxy
or load balancer and forward `Host`, `X-Real-IP`, `X-Forwarded-For`, and
`X-Forwarded-Proto: https` to this listener. The proxy must overwrite the
forwarded-protocol header, not trust a client-supplied value.

Prepare the environment file and replace every example value. Keep it out of
version control and restrict its permissions; generate a new Django secret,
for example with `openssl rand -base64 48`:
```bash
cp .env.production.example .env
chmod 600 .env
```

Set `ALLOWED_HOSTS` to the public hostname, `CSRF_TRUSTED_ORIGINS` to its full
HTTPS origin(s), and `CORS_ALLOWED_ORIGINS` only to the frontend origins that
need cross-origin API access. Configure a real SMTP server and credentials.
The example uses SMTP STARTTLS on port 587. For implicit TLS, set
`EMAIL_USE_TLS=false`, `EMAIL_USE_SSL=true`, and use the provider's SSL port
(usually 465); the two TLS modes cannot be enabled together. Do not expose port
8080 publicly.

Validate the merged config and start the stack:
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
docker compose -f docker-compose.yml -f docker-compose.prod.yml logs --tail=100 init web nginx worker beat
curl -fsS http://127.0.0.1:${PRODUCTION_HTTP_PORT:-8080}/healthz
```

Check `init` completed successfully before relying on the application. It runs
`migrate --noinput` and `collectstatic --noinput`; if either command fails,
dependent services do not start. Static assets and uploaded media are stored in
named volumes and shared read-only with Nginx for serving. MySQL, Redis, media,
and static volumes survive container recreation, but Docker volumes are not
backups: arrange encrypted, off-host database and media backups and test
restores. Take a backup before schema-changing releases. This stack runs one
Celery beat instance and stores uploads locally; use shared object storage and a
distributed deployment design before scaling across hosts.

After HTTPS is working, review Django's deployment checks and enable HSTS only
after confirming all relevant subdomains support HTTPS:
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec web python manage.py check --deploy
```

Example host-level Nginx TLS proxy location (configure certificates and the
`server_name` in the host's TLS server block):
```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

If the host proxy is behind a CDN or another proxy, configure its trusted
client ranges before deriving client IP headers. The Compose stack does not
provision DNS, TLS certificates, SMTP credentials, host firewall rules,
monitoring, or backups.

To deploy a release, first back up the database and media, then rebuild and
start the updated stack with the commands above. For releases with
non-backward-compatible migrations, schedule maintenance and stop old
application containers before migrating.

The production override can be inspected without starting containers:
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml config
```

## API

Authentication: JWT Bearer token.
```bash
# Get token
curl -X POST http://localhost:8000/auth/jwt/create/ \
  -H "Content-Type: application/json" \
  -d '{"username": "user", "password": "password"}'
```

Endpoints:
```
POST   /auth/users/                  — register
POST   /auth/jwt/create/             — get token
POST   /auth/jwt/refresh/            — refresh token

GET    /api/v1/collects/             — list collections (no payment feed)
POST   /api/v1/collects/             — create collection (with cover image)
GET    /api/v1/collects/{id}/        — collection detail with the 10 most recent payments
PATCH  /api/v1/collects/{id}/        — update (owner only)
DELETE /api/v1/collects/{id}/        — delete (owner only, no payments)

GET    /api/v1/payments/             — list your own payments
POST   /api/v1/payments/             — make a donation
```

Full interactive docs at `/docs/`.

## Seed data
```bash
docker compose exec web python manage.py generate_test_data \
  --users 50 --collects 100 --payments 5000
```

Generates realistic Russian-language collections (birthday, wedding,
new year, other) with occasion-specific titles and descriptions, and
payments with weighted amount distribution (50% small / 30% medium /
15% large / 5% whale).

## Project structure
```
fund_raising/
├── api/v1/
│   ├── collects/     # ViewSet (cached, list/detail serializer split)
│   └── payments/     # ViewSet (payer-scoped), serializers
├── collects/         # Model, services, signals, image utils, tasks
├── payments/         # Model, services, tasks
├── dev_tools/        # generate_test_data management command
└── fund_raising/     # Settings (base / development / production), cache helper
```

## Development
```bash
# Install git hooks (once per clone)
poetry run pre-commit install --hook-type pre-commit --hook-type pre-push

# Linting
docker compose exec web ruff check .

# Type checking
docker compose exec web mypy .

# Run hooks manually for all files
poetry run pre-commit run --all-files
```
## Tests

Tests cover the API, service and task layers:
- collection listing/creation, including cache freshness (a created collect
  appears in the list immediately) and a cache-key regression guard
- permission and visibility enforcement: owner-only writes, payer-scoped
  payment access (list and retrieve)
- domain validation: negative/zero amounts, donations to inactive or expired
  collects, `end_date` in the past, null/missing collect
- duplicate `transaction_id` rejection and delete guards (API 400 + DB PROTECT)
- query-count regression for the collect list (constant, independent of the
  number of payments) and the bounded detail feed
- cover image pipeline: size/format validation, resize, JPEG re-encoding
- payment service unit tests: counter increment, failed duplicate leaves the
  counter intact, direct ORM writes don't touch the counter
- Celery tasks: expired-collect deactivation touches only expired active
  collects; cover processing resizes and re-encodes, no-ops on a missing
  collect or cover

```bash
# Run with coverage (outputs term-missing summary + htmlcov/)
pytest

# Quick run without coverage
pytest --no-cov
```
