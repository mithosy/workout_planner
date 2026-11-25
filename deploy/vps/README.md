# VPS runbook — one server, many small apps

How the owner's Hostinger KVM VPS (Ubuntu 24.04, 2 vCPU, 8 GB, `187.127.174.206`) is laid out and
operated, and how the AI Workout Planner is deployed on it as `https://anywhere.nayef.cloud`
(issue #64). Design and evidence are in [docs/deployment.md](../../docs/deployment.md); this file
is the hands-on side. Everything here is reproducible from this folder; nothing in it is secret.

## 1. Layout

```text
Internet ──443/80──▶ /opt/edge        Caddy (Docker, non-root), the ONLY listener on 80/443
                     │                 Caddyfile imports sites/*.caddy; one file per app;
                     │                 automatic Let's Encrypt certificates per hostname
                     │ Docker network `edge` (shared, created once)
          ┌──────────┼───────────────────────────┐
          ▼          ▼                           ▼
   /opt/anywhere   /opt/status                /opt/<next-app>
   backend:8000    uptime-kuma:3001           whatever it runs
   frontend:3000   status.nayef.cloud         <name>.nayef.cloud
   anywhere.nayef.cloud
   data/awp.db  ← the one SQLite file (bind mount, uid 10001)
   backups/     ← nightly awp-YYYYMMDD.db, 14 kept (systemd timer)
```

| Path on the server | Source in this folder | Runs as |
|---|---|---|
| `/opt/edge/{docker-compose.yml,Caddyfile,sites/,landing/}` | `edge/` | Caddy, uid 10002 |
| `/opt/anywhere/{docker-compose.yml,deploy.sh,backup.sh,.env}` | `anywhere/` | backend and frontend, uid 10001 |
| `/opt/status/docker-compose.yml` | `status/` | Uptime Kuma, uid 10003 |
| `/etc/systemd/system/awp-backup.{service,timer}` | `anywhere/` | root (runs `backup.sh`) |
| `/home/deploy/.ssh/authorized_keys` | written by `bootstrap.sh` | the GitHub Actions deploy user |

DNS: `nayef.cloud` and `*.nayef.cloud` are A records to the server, `www` a CNAME to the apex, so
every new subdomain resolves without a DNS change. The landing page at `https://nayef.cloud`
lists the apps (`edge/landing/index.html`).

## 2. Fresh server, step by step (done 24 Nov 2026)

1. Add your public key to `root`, verify the host key fingerprint out of band, then
   `apt update && apt upgrade -y && reboot`.
2. From the repository root: `rsync -a deploy/vps/ root@HOST:/opt/vps-setup/ && ssh root@HOST bash /opt/vps-setup/bootstrap.sh`.
   Idempotent. It installs Docker Engine + compose from Docker's repository, enables `ufw`
   (22, 80, 443/tcp, 443/udp), `fail2ban` (sshd jail on the systemd journal), unattended
   security upgrades with an automatic reboot at 04:30 UTC when a kernel asks for one, writes
   `/etc/ssh/sshd_config.d/00-hardening.conf` (keys only, root by key only), creates the `deploy`
   user (docker group, key locked to `/opt/anywhere/deploy.sh`), the folders above with their
   owners, the `edge` network and the backup timer. It prints the deploy key's **public** half.
3. **sshd:** open a second terminal and confirm `ssh root@HOST` still works by key, then
   `systemctl reload ssh`; `ssh -o PreferredAuthentications=password root@HOST` must now say
   `Permission denied (publickey)`.
4. **Secrets, on the server only** (`umask 027`):
   `cd /opt/anywhere && sed "s/^AWP_ADMIN_USERNAME=$/AWP_ADMIN_USERNAME=nayef/; s/^AWP_ADMIN_PASSWORD=$/AWP_ADMIN_PASSWORD=$(openssl rand -base64 18)/" .env.example > .env && chown root:deploy .env && chmod 660 .env` (group-writable so `deploy.sh` can record the running tag).
   The backend creates that admin on its first start (#72) and ignores the two variables once a
   user exists. Read the password later with `sudo grep ADMIN_PASSWORD /opt/anywhere/.env`; never
   paste it into a chat, issue or commit. Every further account is created on `/admin`. Optional keys (`AWP_AI_API_KEY`, `AWP_ROBOFLOW_API_KEY`) go
   in the same file; the stack is restarted with `docker compose up -d` to pick them up. With an
   AI key present, photo recognition uses that provider's vision model by default (#77);
   `AWP_RECOGNITION_PROVIDER=roboflow|vision|both` in the same file pins the mode.
5. **GitHub Actions secrets** (`gh secret set`, values never printed):
   `VPS_HOST` = the IP, `VPS_USER` = `deploy`, and
   `ssh root@HOST cat /root/awp-deploy-key | gh secret set VPS_SSH_KEY`, then
   `ssh root@HOST shred -u /root/awp-deploy-key` so the private half exists only in GitHub.
   Pin the host key: `deploy/vps/known_hosts` holds `IP ssh-ed25519 …` copied from the server's
   `/etc/ssh/ssh_host_ed25519_key.pub` (the workflow uses `StrictHostKeyChecking=yes`).
6. `cd /opt/edge && docker compose up -d`, `cd /opt/status && docker compose up -d`. Caddy obtains
   the certificates within seconds (`docker logs edge-caddy | grep "certificate obtained"`).
7. First deploy: merge (or push) the workflow, or run it by hand (§4). `deploy.sh` pulls the two
   images and starts the stack; `https://anywhere.nayef.cloud/api/health` answers `status: ok`.
8. Uptime Kuma: open `https://status.nayef.cloud`, choose the embedded SQLite database, create
   the admin account (owner only), add two HTTP monitors — `https://anywhere.nayef.cloud/api/health`
   (keyword `"status":"ok"`) and `https://anywhere.nayef.cloud/` — and, if wanted, a status page.

## 3. Day to day

| Task | Command (on the server, as root) |
|---|---|
| What is running | `docker ps`; `cd /opt/anywhere && docker compose ps` |
| Logs | `docker logs -f anywhere-backend` · `docker logs -f anywhere-frontend` · `docker logs -f edge-caddy` (JSON access log) |
| Restart the app | `cd /opt/anywhere && docker compose restart` (data in `./data` is untouched) |
| Redeploy the recorded tag | `/opt/anywhere/deploy.sh` (needs the images locally or a registry login, see §4) |
| Reload Caddy after editing a site file | `cd /opt/edge && docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile` |
| Backup now | `/opt/anywhere/backup.sh` → `backups/awp-YYYYMMDD.db`, integrity-checked |
| Timer state | `systemctl list-timers awp-backup.timer` · `journalctl -u awp-backup.service` |
| Firewall / bans | `ufw status verbose` · `fail2ban-client status sshd` |
| Manage users | https://anywhere.nayef.cloud/admin as an admin (create, deactivate, reset password, promote); a reset ends that user's sessions |
| Hand existing rows to the admin (once, after #72) | `cd /opt/anywhere && docker compose exec backend python -m app.accounts backfill` — steps in [docs/deployment.md §4](../../docs/deployment.md#4-procedures) |
| End every session at once | delete the `cookie_signing_key` row from `app_meta` and `docker compose restart backend` (command in docs/deployment.md §4); a new key is generated on start |

## 4. Deploy pipeline (`.github/workflows/deploy-vps.yml`)

On every push to `main` the workflow builds `ghcr.io/mithosy/awp-backend` and
`ghcr.io/mithosy/awp-frontend` (tags: the commit SHA and `latest`), pushes them to GitHub's
registry, then runs over SSH as `deploy`:

```text
printf '%s\n' "$GITHUB_TOKEN" | ssh deploy@VPS deploy <sha> <github-actor>
```

The deploy key is bound to `/opt/anywhere/deploy.sh` (`command=` in `authorized_keys`, no pty, no
forwarding), so that key can do nothing else. The script logs in to GHCR with the workflow's own
short-lived token (from stdin, never echoed), pulls, `docker compose up -d`, waits for the
backend health check, prunes images unused for a week, logs out and prints the public health
check. **No long-lived registry token is stored on the server** and the images stay private.

- **Rollback:** Actions → *Deploy to VPS* → *Run workflow* with `tag` = an earlier commit SHA
  (build is skipped, that image is pulled). The SQLite schema is additive-only, so older code
  tolerates newer tables.
- **Manual pull on the server** needs a login because the images are private: either re-run the
  workflow, or (optional) create a fine-grained personal access token with read access to packages,
  `docker login ghcr.io` once as root, and `deploy.sh <sha>` works offline from Actions. Not
  needed for normal operation; nothing in this repo assumes it.
- Build locally for a test: `docker build -f deploy/vps/backend.Dockerfile .` from the root and
  `docker build -f ../deploy/vps/frontend.Dockerfile .` from `frontend/`.

## 5. Backups

Nightly at 03:15 UTC `awp-backup.timer` runs `backup.sh`: Python's `sqlite3` backup API inside the
running backend container copies `/var/data/awp.db` consistently to `/backups/awp-YYYYMMDD.db`
(bind mount `/opt/anywhere/backups`), `PRAGMA integrity_check` must say `ok`, files older than 14
days are deleted. Restore: `docker compose stop backend`, copy the file over
`/opt/anywhere/data/awp.db` (keep uid 10001), `docker compose start backend`.

Second layer: Hostinger VPS snapshots/backups in the hPanel (owner's account). An off-server copy
(e.g. `rsync` of `backups/` to the owner's machine or an object store) is a documented follow-up
until the owner names a destination.

## 6. Adding another app

1. `mkdir /opt/<app>` with a `docker-compose.yml` that joins the external network `edge` with an
   alias (`<app>-web`), publishes **no** ports, runs as a non-root user, and keeps its state in a
   bind mount under `/opt/<app>/`.
2. One site file `/opt/edge/sites/<app>.caddy`:
   `<app>.nayef.cloud { import common  reverse_proxy <app>-web:PORT }`, then reload Caddy (§3).
   The certificate is issued on the first request thanks to the wildcard DNS record.
3. Add a line to `/opt/edge/landing/index.html` and a monitor in Uptime Kuma.
4. Commit the compose and site files under `deploy/` in that app's repository (or here under
   `deploy/vps/<app>/`) so the server stays reproducible.

## 7. Security checklist (state on 24 Nov 2026)

- [x] `ufw` active: 22, 80, 443/tcp, 443/udp only; Docker publishes only Caddy's ports
- [x] sshd: `PasswordAuthentication no`, `KbdInteractiveAuthentication no`, `PermitRootLogin prohibit-password`
- [x] `fail2ban` sshd jail (aggressive mode, 5 tries / 10 min → 1 h ban)
- [x] unattended security upgrades with automatic reboot at 04:30 UTC
- [x] every container runs as a dedicated non-root uid; app containers publish no ports
- [x] secrets only in `/opt/anywhere/.env` (660 root:deploy, unreadable to others) and GitHub Actions secrets
- [x] sign-in per user (#72): argon2id password hashes, HttpOnly signed cookie tied to the user's session version, 5 failed logins/min/IP → 429, admin API 404 for members
- [x] Caddy: HSTS, nosniff, DENY framing, strict referrer, 12 MB request-body cap on the app
- [x] `deploy` key restricted to one script; the workflow pins the server's host key
