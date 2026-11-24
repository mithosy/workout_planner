# Deployment (issues #7, #64)

**Status (24 Nov 2026):** the whole app runs on the owner's Hostinger KVM VPS at
**https://anywhere.nayef.cloud** — frontend and API on one origin behind one Caddy edge, deployed
by GitHub Actions on every push to `main`. Monitoring at https://status.nayef.cloud, landing page
at https://nayef.cloud. The earlier plan (frontend on Vercel, backend on Render) is **retired**:
the Render service was never created and the Vercel project (`awp-frontend-orcin.vercel.app`) is
left as is until the owner deletes it from their Vercel account (§9). Hands-on commands are in
[deploy/vps/README.md](../deploy/vps/README.md); this document holds the decision, the layout,
the procedures and the evidence.

## 1. Requirements that drive the choice

- One backend instance that **owns the SQLite file on a durable disk** (brief §3). Serverless or
  ephemeral filesystems lose the data on every deploy.
- Stable HTTPS for frontend and backend; restrictive CORS to the exact frontend origin.
- Secrets only in host configuration (the first admin's password, optional provider keys).
- Small, cheap, reproducible from the repository; room for the owner's other apps later.

## 2. Decision: one VPS, one edge, one folder per app

| Role | Choice | Why |
|---|---|---|
| Host | Hostinger KVM VPS already owned (Ubuntu 24.04, 2 vCPU, 8 GB, 95 GB disk) | No new provider or payment method; the disk is the durable volume; the owner wants more apps on it |
| Edge | **Caddy** in Docker at `/opt/edge`, the only listener on 80/443, automatic Let's Encrypt certificates | One site file per app, TLS without cron jobs; `*.nayef.cloud` wildcard DNS makes every subdomain resolvable |
| App | `/opt/anywhere`: `backend` (python 3.12 slim, `uv sync --locked --no-dev`, uvicorn) and `frontend` (Next.js 16 standalone) in Docker Compose, both non-root, no published ports, joined to the shared `edge` network | Reproducible images built in CI; the SQLite file is a bind mount on the VPS disk |
| Origin | **One**: `/api/*` → backend, everything else → frontend | No cross-site cookie (`SameSite=Lax` again), no CORS preflights, one certificate |
| Images | Built by GitHub Actions and pushed to GHCR (`ghcr.io/mithosy/awp-backend`, `awp-frontend`, tags = commit SHA + `latest`), pulled by the server with the workflow's short-lived token | The repository is private; this keeps the images private without storing a registry token on the server |
| Monitoring | Uptime Kuma at `/opt/status` | One container, its own SQLite, web UI the owner controls |
| Cost | **$0 beyond the VPS the owner already pays for** | vs ≈ $7.25/month planned for Render + Vercel |

Rejected: Render Starter + disk (needs a payment method and a second provider; the VPS exists),
Fly.io (same), Vercel for the frontend (kept the cross-site cookie and a second host for no gain
once the backend has a home). Full earlier price comparison: PR 14 history of this file.

### Layout

```text
Browser ──HTTPS──▶ Caddy (/opt/edge, :80/:443)          nayef.cloud        → static landing page
                   │  sites/anywhere.caddy                 www.nayef.cloud    → 301 to the apex
                   │  sites/status.caddy                   status.nayef.cloud → Uptime Kuma
                   │  sites/landing.caddy                  anywhere.nayef.cloud:
                   │                                        /api/* → anywhere-backend:8000
                   │  Docker network `edge`                 /*     → anywhere-frontend:3000
      ┌────────────┴─────────────┐
      ▼                          ▼
 /opt/anywhere                 /opt/status
  backend  (uvicorn, uid 10001) kuma (uid 10003)
  frontend (node, uid 10001)    data/kuma.db
  data/awp.db  ← SQLite (bind mount)
  backups/awp-YYYYMMDD.db ← nightly, 14 kept
```

The server-side files are committed under [`deploy/vps/`](../deploy/vps/) (Dockerfiles, compose
files, Caddyfile and site files, `bootstrap.sh`, `deploy.sh`, `backup.sh`, systemd units,
pinned host key). Adding another app = one folder under `/opt` and one `.caddy` file
([runbook §6](../deploy/vps/README.md#6-adding-another-app)).

## 3. Configuration

**Backend container** (`deploy/vps/anywhere/docker-compose.yml` + `/opt/anywhere/.env`):
`AWP_ENVIRONMENT=production` (write gate mandatory, generic 500s), `AWP_DATABASE_URL=sqlite:////var/data/awp.db`
(bind mount `/opt/anywhere/data`), `AWP_CORS_ORIGINS=["https://anywhere.nayef.cloud"]` (the one
exact origin; same-origin requests need no CORS but the allow-list stays restrictive),
**`AWP_COOKIE_SAMESITE=lax`** (new in #64), **`AWP_ADMIN_USERNAME` / `AWP_ADMIN_PASSWORD`** (#72:
read only while the `users` table is empty, generated on the server, stored only in
`/opt/anywhere/.env`, 660 root:deploy; `AWP_ACCESS_SECRET` is retired), `AWP_AI_API_KEY`
and `AWP_ROBOFLOW_API_KEY` empty unless the owner places them there (hybrid then falls back to
rules with reason `no_key`; recognition answers 503). **Photo recognition (#77):**
`AWP_RECOGNITION_PROVIDER` (`vision` | `roboflow` | `both`; unset = `vision` whenever
`AWP_AI_API_KEY` is set, so the live server, which runs OpenAI `gpt-6-luna`, switches from the
Roboflow detector to the vision model on the first deploy after #77 without any change to
`.env`; set `both` to keep the detector alongside, `roboflow` to keep the old behaviour) and
`AWP_RECOGNITION_VISION_MODEL` (optional; defaults to `AWP_AI_MODEL`). The vision call costs a
fraction of a cent per photo at `gpt-6-luna` prices (`docs/equipment-recognition.md` §6).

**Frontend image:** built with `NEXT_PUBLIC_API_URL=""`, so `API_BASE_URL` is the empty string and
every request goes to `/api/...` on the page's own origin (`frontend/lib/api.ts`). `next.config.ts`
sets `output: "standalone"`, so the image carries only the traced server, not `node_modules`.

### Cookie note (replaces the cross-site note)
With Vercel + Render the frontend and the API were different sites, so the cookie had to be
`SameSite=None; Secure`. On the VPS both share `https://anywhere.nayef.cloud`, so `SameSite=Lax`
is correct and strictly tighter. `AWP_COOKIE_SAMESITE` (`backend/app/config.py`) decides: `auto`
(default) keeps the old behaviour — `none` in production, `lax` elsewhere — so nothing changes for
anyone who still runs the two-site layout; `lax`/`strict`/`none` override it; `none` always implies
`Secure`. Tests: `backend/tests/test_auth.py` (`…_lax_when_one_origin`, `…_none_forces_secure…`).

## 4. Procedures

**First deploy of a fresh server** — [runbook §2](../deploy/vps/README.md#2-fresh-server-step-by-step-done-24-nov-2026)
(bootstrap script, sshd check, secrets on the server only, GitHub secrets, edge + status up, first
workflow run, Uptime Kuma account).

**Deploy:** merge to `main` → *Deploy to VPS* workflow → images built and pushed → the server pulls
and restarts (`deploy.sh`), waits for the backend health check and prints the public health
check. ≈ 4–6 minutes end to end. **Rollback:** run the workflow by hand with an earlier commit SHA
as `tag`. **Restart without redeploy:** `docker compose restart` in `/opt/anywhere`.

**Accounts (#72):** users are managed on https://anywhere.nayef.cloud/admin by the admin; a
password reset there ends that user's sessions. To end **every** session at once, delete the
signing key: `docker compose exec backend python -c "from sqlalchemy import text; from app.db import get_engine; e=get_engine(); c=e.begin(); c.execute(text(\"DELETE FROM app_meta WHERE key='cookie_signing_key'\")); c.commit()"`
then `docker compose restart backend` (a new key is generated on start). A forgotten admin
password: another admin resets it on the admin page; with no other admin, run
`docker compose exec backend python -m app.accounts backfill --help` for the module, then
`docker compose exec backend python -c "from sqlalchemy.orm import Session; from app import accounts; from app.db import get_engine; s=Session(get_engine()); u=accounts.get_user_by_username(s,'USERNAME'); accounts.set_password(s,u,'NEW-TEMPORARY-PASSWORD',temporary=True); s.commit()"`
on the server (the shell history is the only place that password appears; clear it).

**Migration to accounts (#72), after merging PR 73 and PR 2** — run once, on the server as root:

1. `/opt/anywhere/backup.sh` — a copy from before the schema gains `users`, `profiles`, `app_meta`.
2. `umask 027; cd /opt/anywhere` and add two lines to `.env` (the file keeps its 660 root:deploy
   mode): `AWP_ADMIN_USERNAME=<your username>` and `AWP_ADMIN_PASSWORD=$(openssl rand -base64 18)`
   written out, e.g. `printf 'AWP_ADMIN_USERNAME=nayef\nAWP_ADMIN_PASSWORD=%s\n' "$(openssl rand -base64 18)" >> .env`.
   Read the password back with `sudo grep ADMIN_PASSWORD .env` on the server only; never paste it
   anywhere. `AWP_ACCESS_SECRET` can be deleted from the file.
3. Deploy: the merge to `main` runs *Deploy to VPS*; or `docker compose up -d backend` if the new
   image is already there. On start the backend adds the tables and the `locations.user_id`
   column and creates the admin (the log says `created the first admin account`).
4. `docker compose exec backend python -m app.accounts backfill` — the existing location
   (`VPS check 2026-11-24`), its photos and session 1 become the admin's; the output says how many
   rows moved and that `locations` was rebuilt without the old global unique name. Idempotent.
5. Sign in at https://anywhere.nayef.cloud with the new username and password; open Edit profile
   (the browser's old profile is imported once) and `/admin`. The two variables can stay in
   `.env` (ignored from now on) or be removed.
6. Rollback within the window: `docker compose stop backend`, copy the step-1 backup over
   `data/awp.db`, redeploy the previous tag (§4 rollback). The older code ignores the new tables.

The Actions deploy key: `ssh-keygen` a new pair on
the server, replace the line in `/home/deploy/.ssh/authorized_keys` (keep the `command=` prefix),
`gh secret set VPS_SSH_KEY` from the file, shred the file.

**Backups:** nightly online SQLite backup (Python's backup API inside the container, integrity
checked, 14 days) to `/opt/anywhere/backups`; Hostinger snapshots as the second layer; off-server
copy = follow-up ([runbook §5](../deploy/vps/README.md#5-backups)).

**Adding another app:** [runbook §6](../deploy/vps/README.md#6-adding-another-app).

## 5. Security checklist (verified online 24 Nov 2026)

- [x] `POST /api/locations` and `POST /api/sessions` without a cookie → 401; `GET /api/sessions` → 401
- [x] Login with a wrong secret 6× → 429
- [x] Cookie flags: `HttpOnly; Secure; SameSite=Lax; Path=/`
- [x] **#72 migration, verified online 2026-11-24 20:2xZ (PR 73 live):** `GET /api/locations` without a cookie → 401; login with a wrong password 6× → 429; `GET /api/admin/users` without the admin role → 404; backfill assigned the existing location (with its photo) to the admin, second run assigned 0
- [x] **PR 2 (#75) live, verified online 2026-11-24 ≈20:45Z** through the API from the server with a temporary member account (`migration-check`, deactivated afterwards): `/admin` page 200; member created with a temporary password → 403 on everything until changed → after the change the member's locations list is empty while the admin's shows the existing location; the member gets 404 on the admin API and on the admin's photo list; a password change in a second session ends the first one; deactivation → 401 on the next request and 403 on sign-in; the admin cannot deactivate themselves (409). Verified locally by `tests/test_isolation.py`, `tests/test_admin.py` and `e2e/accounts.spec.ts`; passwords are argon2id hashes (`argon2-cffi`), never logged (test), the sign-in cookie is an HMAC-SHA256 token tied to the user's session version
- [x] `curl -I` with a foreign `Origin` shows no `Access-Control-Allow-Origin`
- [x] Valid certificate (Let's Encrypt), HSTS, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`
- [x] Host: `ufw` 22/80/443 only, sshd keys only, fail2ban sshd jail, unattended upgrades, every container non-root, no app port published ([runbook §7](../deploy/vps/README.md#7-security-checklist-state-on-24-nov-2026))
- [x] No secret in the repo (CI hygiene job), none in responses or logs (tests); the sign-in secret exists only in `/opt/anywhere/.env`
- [x] Any demo data is synthetic; no personal data

## 6. Evidence

| Item | Value |
|---|---|
| App URL | https://anywhere.nayef.cloud (frontend + `/api`) |
| Health | `GET /api/health` → `{"status":"ok","database_ready":true,"environment":"production"}` |
| Status page | https://status.nayef.cloud (Uptime Kuma; admin account to be created by the owner) |
| Landing | https://nayef.cloud |
| Persistence after restart | **done 2026-11-24 15:31:38Z**: journey through the API (location `VPS check 2026-11-24` → 30-min rules plan, 5 exercises → session 1 → set 1 (10 × 12 kg) → completed 15:31:04Z); `docker compose restart` at 15:31:38Z; `GET /api/sessions` at 15:31:51Z still lists session 1 with 1 set |
| Persistence after redeploy | **done 2026-11-24 15:35:52Z**: *Deploy to VPS* run 45427122691 built and deployed tag `b4054a11…` (both containers recreated, backend healthy); `GET /api/sessions` at 15:36:13Z still lists session 1 with 1 set; an earlier run (45426645719) failed before touching the stack because `.env` was not writable by the deploy user — fixed (660) |
| First backup | `backups/awp-20261124.db` (86 MB, `PRAGMA integrity_check` = ok) at 15:31Z; timer next 2026-11-25 03:21Z |
| Accounts migration (#72) | **done 2026-11-24 ≈20:25Z**: `backup.sh` rewrote `backups/awp-20261124.db` from the pre-#72 schema at 20:21Z; `AWP_ADMIN_USERNAME` / `AWP_ADMIN_PASSWORD` appended to `/opt/anywhere/.env` (660 root:deploy) before *Deploy to VPS* run 45479579677 (tag `b28e5bec`) recreated the containers; the backend created the admin on start (`/api/auth/status` → `configured: true`); `python -m app.accounts backfill` → `1 location(s) assigned to 'nayef'; locations table rebuilt`, second run `0`; login as the admin → `role: admin`, `GET /api/locations` lists the one existing location with its cover photo. **PR 2 (#75) deployed ≈20:40Z** (run 45481857079, tag `e19291aa`); the admin-flow and isolation checks in §5 passed online; the test account `migration-check` is left deactivated as evidence (reactivate or ignore) |
| Fresh-clone reproducibility | **done 2026-11-07** at `8c0de1e` on macOS 27.2 / Python 3.12.14 / Node 26.5.0: `uv sync --locked`, `ruff check`, catalog check, `pytest` → 330 passed, `run_evaluation.py --check` → byte-identical, `npm ci`, lint, typecheck, `next build` → all pass using only README commands |

## 7. Follow-ups (owner's steps and open items)

1. **Uptime Kuma admin account:** open https://status.nayef.cloud, keep the embedded SQLite
   database, create the admin account, add the two monitors (`/api/health` with keyword
   `"status":"ok"`, and `/`). Claude never sets a password for the owner.
2. **Vercel:** delete the `awp-frontend` project (or point it at the VPS); see §9.
3. **Off-server backup copy:** `rsync` of `/opt/anywhere/backups/` to a machine or bucket the
   owner names; Hostinger snapshots cover the server itself meanwhile.
4. **Optional:** Dozzle at `logs.nayef.cloud` behind Caddy `basic_auth` (the owner creates the
   hash with `caddy hash-password`); a favicon for the frontend (`/favicon.ico` is 404 today, as
   it was on Vercel).
5. **Provider keys:** `AWP_AI_API_KEY` / `AWP_ROBOFLOW_API_KEY` in `/opt/anywhere/.env` when the
   owner authorises the cost, then `docker compose up -d backend`. Since #77 the AI key also
   powers photo recognition (`AWP_RECOGNITION_PROVIDER`, default `vision`); to pin a mode, add
   the line to `.env` and restart the backend the same way.

## 8. Grader access

The repository is private. Options for the owner to decide: invite graders as read-only
collaborators (`gh repo add-collaborator`, preferred), or make the repository public at
submission time. For the hosted demo the owner creates a grader account on
https://anywhere.nayef.cloud/admin and shares its temporary password through the course channel,
never in the repo; the grader sees only that account's data and can be deactivated afterwards. Claude changes neither visibility nor collaborators unilaterally.

## 9. Retired: Vercel and Render

- **Vercel** (`awp-frontend`, https://awp-frontend-orcin.vercel.app): deployed 2026-11-07, never
  had a working backend. It still serves the old build pointing at a Render hostname that does not
  exist. Owner's step: delete the project in the Vercel dashboard (or add a redirect to
  `https://anywhere.nayef.cloud`); nothing in this repository references it any more apart from
  this section. The `.vercel` folder stays ignored.
- **Render**: `render.yaml` was removed in #64; no service was ever created, nothing to delete.
