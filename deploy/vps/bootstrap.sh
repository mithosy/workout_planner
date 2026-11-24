#!/usr/bin/env bash
# One-time (idempotent) setup of a fresh Ubuntu 24.04 VPS as the small multi-app platform
# described in deploy/vps/README.md (issue #64). Run as root after `apt upgrade` and a reboot:
#   rsync -a deploy/vps/ root@HOST:/opt/vps-setup/ && ssh root@HOST bash /opt/vps-setup/bootstrap.sh
# It installs Docker, hardens the host (ufw, fail2ban, unattended-upgrades, key-only sshd),
# creates the `deploy` user for GitHub Actions, lays out /opt/{edge,anywhere,status} and the
# shared `edge` network. It never writes a secret: .env files and the deploy key's private half
# are handled by the operator (README §4–5).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
SRC="$(cd "$(dirname "$0")" && pwd)"
log() { printf '\n== %s\n' "$*"; }

log "base packages"
apt-get install -y -q ca-certificates curl gnupg ufw fail2ban unattended-upgrades sqlite3 rsync

log "Docker Engine + compose plugin from Docker's repository"
if ! command -v docker >/dev/null; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
install -m 0644 /dev/stdin /etc/docker/daemon.json <<'JSON'
{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "5" } }
JSON
systemctl enable --now docker
systemctl restart docker
docker network inspect edge >/dev/null 2>&1 || docker network create edge

log "firewall: SSH, HTTP, HTTPS only"
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw allow OpenSSH >/dev/null
ufw allow 80,443/tcp >/dev/null
ufw allow 443/udp >/dev/null          # HTTP/3
ufw --force enable >/dev/null
ufw status verbose | sed -n '1,4p;/^--/,$p'

log "fail2ban: sshd jail (systemd journal backend — Ubuntu 24.04 has no auth.log)"
install -m 0644 /dev/stdin /etc/fail2ban/jail.local <<'INI'
[DEFAULT]
backend = systemd
bantime = 1h
findtime = 10m
maxretry = 5

[sshd]
enabled = true
mode = aggressive
INI
systemctl enable --now fail2ban
systemctl restart fail2ban

log "unattended-upgrades: security updates nightly, reboot at 04:30 UTC when a kernel asks for it"
install -m 0644 /dev/stdin /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
CONF
install -m 0644 /dev/stdin /etc/apt/apt.conf.d/52vps-reboot <<'CONF'
Unattended-Upgrade::Remove-Unused-Dependencies "true";
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
CONF
systemctl enable --now unattended-upgrades

log "sshd: keys only, root by key only (00- sorts first, so it wins over the cloud-init files)"
install -m 0644 /dev/stdin /etc/ssh/sshd_config.d/00-hardening.conf <<'CONF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
PubkeyAuthentication yes
X11Forwarding no
MaxAuthTries 4
CONF
sshd -t
# the operator reloads sshd after confirming a second key-based login works (README §3)

log "deploy user for GitHub Actions (docker group; its key is locked to /opt/anywhere/deploy.sh)"
id deploy >/dev/null 2>&1 || useradd --system --create-home --shell /bin/bash --groups docker deploy
install -d -m 0700 -o deploy -g deploy /home/deploy/.ssh
if [ ! -f /root/awp-deploy-key ]; then
  ssh-keygen -q -t ed25519 -N '' -C 'awp-deploy@github-actions' -f /root/awp-deploy-key
fi
pub="$(cat /root/awp-deploy-key.pub)"
line="command=\"/opt/anywhere/deploy.sh\",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty ${pub}"
grep -qF "$pub" /home/deploy/.ssh/authorized_keys 2>/dev/null || echo "$line" >> /home/deploy/.ssh/authorized_keys
chown deploy:deploy /home/deploy/.ssh/authorized_keys; chmod 0600 /home/deploy/.ssh/authorized_keys

log "layout: /opt/edge (Caddy), /opt/anywhere (the app), /opt/status (Uptime Kuma)"
install -d -m 0755 /opt/edge /opt/edge/sites /opt/edge/landing
install -d -m 0700 -o 10002 -g 10002 /opt/edge/data /opt/edge/config
rsync -a "$SRC/edge/docker-compose.yml" "$SRC/edge/Caddyfile" /opt/edge/
rsync -a "$SRC/edge/sites/" /opt/edge/sites/
rsync -a "$SRC/edge/landing/" /opt/edge/landing/

install -d -m 2775 -o root -g deploy /opt/anywhere
install -d -m 0700 -o 10001 -g 10001 /opt/anywhere/data
install -d -m 0755 -o 10001 -g 10001 /opt/anywhere/backups
install -m 0755 -o root -g root "$SRC/anywhere/deploy.sh" "$SRC/anywhere/backup.sh" /opt/anywhere/
install -m 0644 "$SRC/anywhere/docker-compose.yml" "$SRC/anywhere/.env.example" /opt/anywhere/
install -m 0644 "$SRC/anywhere/awp-backup.service" "$SRC/anywhere/awp-backup.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now awp-backup.timer

install -d -m 0755 /opt/status
install -d -m 0700 -o 10003 -g 10003 /opt/status/data
install -m 0644 "$SRC/status/docker-compose.yml" /opt/status/

log "done. Public half of the Actions deploy key (the private half goes into the VPS_SSH_KEY secret, then is deleted from the server):"
cat /root/awp-deploy-key.pub
printf '\nNext: create /opt/anywhere/.env from .env.example, reload sshd, start /opt/edge, /opt/status, deploy the app (README §4-6).\n'
