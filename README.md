# Back office: people, books, staff access

This repo deploys the three systems head office runs on and the glue between them:

| System | What it does for us | Hostname |
| --- | --- | --- |
| Keycloak 26 | Staff single sign-on for every internal system (about 6,000 accounts) | `sso.trentretail.example` |
| Frappe HRMS 15 | People records, payroll, rotas, leave | `people.retail.internal` |
| Akaunting 3 | The books: bank accounts, expenses, supplier bills | `books.retail.internal` |
| payroll-journal | After each payroll run, posts the net pay per cost centre into the books | (no UI) |

Everything is Docker Compose. Prod is one VM at head office behind Traefik;
dev is the same compose on a laptop with an override file.

## Architecture

```
                 office LAN / VPN                      internet
                        |                                  |
                        v                                  v
                +---------------------------------------------------+
                |  traefik  :80 :443   (ACME for sso, internal CA   |
                |           for *.retail.internal, IP allow-list)   |
                +----+--------------------+-------------------+-----+
                     |                    |                   |
      people.retail.internal     books.retail.internal   sso.trentretail.example
                     |                    |                   |
           +---------v--------+   +-------v-------+   +-------v--------+
           | hrms-frontend    |   | books-auth    |   | keycloak       |
           | (nginx)          |   | (oauth2-proxy)|   | --import-realm |
           +---+---------+----+   +-------+-------+   +-------+--------+
               |         |                |                   |
        hrms-backend  hrms-websocket    books (Akaunting)  keycloak-db
        hrms-queue-*  hrms-scheduler      |                (postgres 16)
               |                        books-db
           hrms-db (mariadb 10.11)      (mariadb 11.4)
           hrms-redis-cache/queue         ^
               ^                          |
               |  GET /api/resource/...   |  POST /api/transactions
               +--------- payroll-journal ------+
                          (python, loop every 15 min)
```

Networks: `edge` (Traefik and the three front doors), `sso`, `hrms`, `books`.
The glue sits on `hrms` and `books` only. Nothing but Traefik publishes a host
port in prod.

## Deploy

### Dev (laptop)

```sh
cp .env.example .env            # fill in; change-me values are fine on a laptop
make build-hrms                 # once: builds trentretail/frappe-hrms (20-30 min)
make dev-up
```

The dev override drops Traefik and oauth2-proxy and publishes:

| Service | URL |
| --- | --- |
| Keycloak admin | http://localhost:8081/admin (user from `KEYCLOAK_ADMIN_USER`) |
| HRMS | http://localhost:8082 (`Administrator` / `HRMS_ADMIN_PASSWORD`) |
| Akaunting | http://localhost:8083 (`BOOKS_ADMIN_EMAIL` / `BOOKS_ADMIN_PASSWORD`) |
| payroll-journal health | http://localhost:8084/healthz |

First boot of Akaunting needs `BOOKS_SETUP=true`; set it back to `false`
afterwards or the container re-runs the installer.

### Prod (head office VM)

1. Install Docker Engine and the compose plugin. Clone this repo to `/opt/back-office`.
2. Put the internal CA certificate for `*.retail.internal` at
   `/etc/trentretail/certs/retail-internal.{crt,key}` (mounted read-only into Traefik).
3. `cp .env.example .env`, fill every `change-me` from the password manager,
   `chmod 600 .env`.
4. `make build-hrms` (or pull the tag CI pushed to the registry).
5. `make config` to check both compose shapes and the realm export.
6. `make up`. Keycloak imports `keycloak/realm-trent-retail.json` on first start
   (`--import-realm` is a no-op once the realm exists).
7. Add the cron line from `ops/backup.sh`.

DNS: `sso.trentretail.example` is public (ACME HTTP challenge on port 80).
`people` and `books` resolve only on the internal DNS, and Traefik's
`internal-only` middleware drops anything not from the office or VPN ranges in
`traefik/dynamic/middlewares.yml`.

### Ports

| Port | Prod | Dev |
| --- | --- | --- |
| 80, 443 | Traefik | not used |
| 8080 (in-network) | keycloak, hrms-frontend, payroll-journal health | 8081, 8082, 8084 on localhost |
| 9000 (in-network) | keycloak management (`/health`, `/metrics`) | 9000 on localhost |
| 4180 (in-network) | books-auth (oauth2-proxy) | not started |
| 80 (in-network) | books | 8083 on localhost |

## How SSO is wired

Realm `trent-retail` on Keycloak. Groups and realm roles: `platform-admin`,
`store-manager`, `depot-ops` (sub-groups per depot), `finance`, `hr`,
`marketing`, `till` (service accounts only). Every client gets a `groups` claim
with full group paths; HRMS and OFBiz also get `employee_number` and
`home_site` from user attributes. Password policy: 12+ chars, mixed case, a
digit, no reuse of the last 5, change yearly. Brute force: lock for a growing
wait after 8 failures, max 15 minutes.

Client secrets are `${VAR}` placeholders in the export; Keycloak fills them from
the container environment at import. Rotating one means changing `.env` and
re-creating the secret in the admin console (import does not re-run).

| Client | System | Redirect URI | Notes |
| --- | --- | --- | --- |
| `hrms` | Frappe HRMS | `https://people.retail.internal/api/method/frappe.integrations.oauth2_logins.custom/keycloak` | Social Login Key `keycloak`, provider Custom, base URL `https://sso.trentretail.example/realms/trent-retail/protocol/openid-connect`, auth `/auth`, token `/token`, userinfo `/userinfo`. Users are matched on email; the HR team creates the Employee record first. |
| `akaunting` | Akaunting via oauth2-proxy | `https://books.retail.internal/oauth2/callback` | Akaunting has no OIDC login, so `books-auth` sits in front of it and admits `/finance` and `/platform-admin` only. Users then sign in to Akaunting with their own account (same email). Password login in Akaunting stays on for the glue's service user. |
| `ofbiz` | OFBiz | `https://ofbiz.retail.internal/*` | Configured in the ERP repo. |
| `directus` | Directus | `https://directus.retail.internal/auth/login/keycloak/callback` | Configured in the ERP repo. |
| `suitecrm` | SuiteCRM | `https://crm.retail.internal/*` | Customer-engagement repo. |
| `n8n` | n8n | `https://n8n.retail.internal/rest/sso/oidc/callback` | Customer-engagement repo. |
| `grafana` | Grafana | `https://grafana.retail.internal/login/generic_oauth` | Role mapping on the `groups` claim. |

All clients are confidential, authorization code with PKCE, no implicit or
password grants.

## How the services talk to each other

**payroll-journal → HRMS.** Frappe REST with token auth
(`Authorization: token api_key:api_secret`) as the HRMS user
`payroll-journal@trentretail.example` (role: Payroll User, read only). It lists
`GET /api/resource/Payroll Entry` with
`filters=[["docstatus","=",1],["posting_date",">=",<today - LOOKBACK_DAYS>]]`,
then for each submitted run `GET /api/resource/Salary Slip` with
`filters=[["payroll_entry","=",<name>],["docstatus","=",1]]`, 500 rows a page.

**payroll-journal → Akaunting.** HTTP Basic with the Akaunting user in
`AKAUNTING_USER` (needs the `read-api` permission; it goes straight to the
`books` container on the `books` network, not through oauth2-proxy) and
`?company_id=` on every call. Slips are summed per cost centre (the HRMS
Branch; a slip with no branch uses the Payroll Entry's cost centre) and each
centre becomes one `POST /api/transactions`:

```json
{
  "type": "expense",
  "number": "PAYJ-HR-PRUN-2026-00011-LEEDS-DEPOT",
  "account_id": 2,
  "category_id": 13,
  "paid_at": "2026-11-28 00:00:00",
  "amount": "3557.60",
  "currency_code": "GBP",
  "currency_rate": 1,
  "payment_method": "offline",
  "reference": "HR-PRUN-2026-00011",
  "description": "Payroll HR-PRUN-2026-00011 (2026-11-01 to 2026-11-30) for Leeds Depot: 2 staff, gross 4500.00, deductions 942.40, net 3557.60"
}
```

`amount` is the net pay (what leaves the payroll bank account). Gross and
deductions go in the description for finance to read; the HMRC and pension
liabilities are booked by finance from the HRMS payroll report, not by this
service. Core Akaunting has no journal-entry endpoint (that is the paid
Double-Entry app), which is why these are bank transactions.

**Idempotency.** The transaction `number` is `PAYJ-<payroll entry>-<cost centre>`.
Before posting, the service checks its own ledger (`/var/lib/payroll-journal/posted.json`)
and then `GET /api/transactions?search=number:<number>`. Akaunting also keeps
`number` unique per company, so a duplicate POST is refused with 422 rather than
booked twice. A run that meets an unmapped cost centre posts nothing for that
payroll entry until `services/payroll-journal/cost_centres.json` is updated.

Cost centres: `cost_centres.json` maps each HRMS Branch to the Akaunting expense
category id (Settings > Categories). Adding a store cluster or depot means adding
a line there and rebuilding the image.

### Running the glue by hand

```sh
docker compose run --rm payroll-journal run --dry-run                      # show what would post
docker compose run --rm payroll-journal run --payroll-entry HR-PRUN-2026-00011
docker compose logs -f payroll-journal                                     # the loop
```

Exit codes: 0 posted or nothing to do, 1 upstream or data error (nothing partial
beyond what the log says was posted), 2 config error.

## Operations

**Backups.** `ops/backup.sh` dumps Keycloak (pg_dump), HRMS (mariadb-dump, all
databases, plus the site folder with `site_config.json` and uploads) and Akaunting
(mariadb-dump plus `storage/app`) into `backups/<timestamp>/` with checksums, and
prunes folders older than `BACKUP_RETENTION_DAYS`. The VM's restic job copies
`backups/` off-site. Restore: `docker compose exec -T keycloak-db psql -U keycloak keycloak < keycloak.sql`,
`docker compose exec -T hrms-db mariadb -uroot -p < hrms.sql`, same for books-db,
then untar the site folders into the volumes.

**Upgrades.** Bump the image tag in `docker-compose.yml` (or `HRMS_IMAGE_TAG`
after `make build-hrms`), take a backup, `make up`. Frappe runs its own
migrations: `docker compose exec hrms-backend bench --site people.retail.internal migrate`.
Keycloak and Akaunting migrate on start. Read the release notes for a major
Keycloak version before bumping; the realm export format has moved before.

**Logs.** Every container logs JSON to the Docker json-file driver (20 MB x 5).
`make logs` tails everything; `docker compose logs payroll-journal` for the
glue. Keycloak login and admin events are on in the realm (30 days).

**Health.** `docker compose ps` shows the healthchecks: Keycloak on its
management port, both MariaDBs, Postgres, and the glue's `/healthz`
(503 once a run has failed, with the error in the body).

**Rotating a secret.** Change `.env`, then `docker compose up -d <service>`.
For client secrets also update the client in the Keycloak admin console.

## Development

```sh
cd services/payroll-journal
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check . && python -m pytest
```

CI runs lint, tests, a docker build of the glue, `docker compose config` for
both shapes, a parse of the realm export and shellcheck on `ops/`.
