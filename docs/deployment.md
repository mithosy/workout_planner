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
- Secrets only in host configuration (`AWP_ACCESS_SECRET`, optional provider keys).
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
**`AWP_COOKIE_SAMESITE=lax`** (new in #64), `AWP_ACCESS_SECRET` generated on the server with
`openssl rand -hex 32` and stored only in `/opt/anywhere/.env` (660, root:deploy), `AWP_AI_API_KEY`
and `AWP_ROBOFLOW_API_KEY` empty unless the owner places them there (hybrid then falls back to
rules with reason `no_key`; recognition answers 503).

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

**Secret rotation:** edit `AWP_ACCESS_SECRET` in `/opt/anywhere/.env`, `docker compose up -d backend`;
every cookie becomes invalid (sign in again). The Actions deploy key: `ssh-keygen` a new pair on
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
   owner authorises the cost, then `docker compose up -d backend`.

## 8. Grader access

The repository is private. Options for the owner to decide: invite graders as read-only
collaborators (`gh repo add-collaborator`, preferred), or make the repository public at
submission time. The hosted demo needs the access secret for writes; the owner reads it from
`/opt/anywhere/.env` on the server and shares it with graders through the course channel, never in
the repo. Claude changes neither visibility nor collaborators unilaterally.

## 9. Retired: Vercel and Render

- **Vercel** (`awp-frontend`, https://awp-frontend-orcin.vercel.app): deployed 2026-11-07, never
  had a working backend. It still serves the old build pointing at a Render hostname that does not
  exist. Owner's step: delete the project in the Vercel dashboard (or add a redirect to
  `https://anywhere.nayef.cloud`); nothing in this repository references it any more apart from
  this section. The `.vercel` folder stays ignored.
- **Render**: `render.yaml` was removed in #64; no service was ever created, nothing to delete.
