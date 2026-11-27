# Deploy the demo on one EC2 t3.micro (HTTPS, persistent database)

## Production path (current): GitHub builds, the server pulls
Server: one EC2 t3.small (Ubuntu, x86_64, Sydney), `54.79.94.55`, name `54-79-94-55.sslip.io`. Flow: push to `main` -> GitHub Actions (`.github/workflows/deploy.yml`) builds a linux/amd64 image and pushes `ghcr.io/padiyaryadav/setuhaul:main` and `:<commit sha>` -> a cron job on the server pulls `:main` every 2 minutes and recreates the app only if the image changed (`deploy/server_update.sh`). GitHub has no access to the server (SSH stays restricted to your IP). Files: `deploy/docker-compose.prod.yml`, `deploy/server_update.sh`, `deploy/backup_db.sh`. Sections 0 to 9 below are the older build-on-the-server path (still valid for a local try, section 0).

### First-time server setup (once)
```
# 1. Docker and compose present?
docker --version && docker compose version          # if missing: sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 && sudo usermod -aG docker ubuntu (log out and in)
# 2. Only the deploy/ folder is needed on the server (no source code). From YOUR computer:
ssh ubuntu@54.79.94.55 'mkdir -p ~/setuhaul/deploy'
scp deploy/docker-compose.prod.yml deploy/Caddyfile deploy/server_update.sh deploy/backup_db.sh deploy/env.server.example ubuntu@54.79.94.55:~/setuhaul/deploy/
# 3. On the server: the secrets file, typed by hand, never committed
cd ~/setuhaul/deploy && chmod +x server_update.sh backup_db.sh
umask 077 && cp env.server.example .env && nano .env && chmod 600 .env
# 4. Log in to GHCR with a read:packages token (a classic personal access token with ONLY read:packages), typed on the server
docker login ghcr.io -u padiyarYadav                # paste the token at the prompt; it is stored in ~/.docker/config.json
# 5. First start
./server_update.sh && docker compose -f docker-compose.prod.yml ps
# 6. Cron: update every 2 minutes, backup daily
crontab -e
*/2 * * * * /home/ubuntu/setuhaul/deploy/server_update.sh >> /home/ubuntu/deploy.log 2>&1
15 3 * * * /home/ubuntu/setuhaul/deploy/backup_db.sh >> /home/ubuntu/backup.log 2>&1
```
`deploy/.env` variable NAMES (values only on the server): `AUTH_SECRET` (16+ characters, `openssl rand -hex 24`: signs every login token), `ADMIN_PASSWORD` (12+ characters, REQUIRED: the default admin login, user `admin` unless `ADMIN_USERNAME` is set), optional `STAFF_ACCOUNTS` (extra warehouse / ops / admin logins, below), optional `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `OPENROUTER_NBA_MODEL`, `LLM_MAX_TOTAL_TOKENS`, `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, `SETUHAUL_DEMO_START`, `SETUHAUL_DOMAIN` (defaults to `54-79-94-55.sslip.io`), `SETUHAUL_IMAGE` (rollback only, below). `SETUHAUL_ENV=prod` and `SETUHAUL_RECONCILE=off` are fixed in `docker-compose.prod.yml` (prod refuses to start without a valid `SETUHAUL_DEMO_START`; the bad-data sweep is the ops screen button).
**GHCR package visibility:** a package pushed by Actions is PRIVATE by default and linked to the repository, so the server needs the one-time `docker login` above. (Making it public removes the login but publishes the image; do not, the repository is private course material.) If the pull ever says "denied", the token expired or lacks `read:packages`: `server_update.sh` then logs `PULL FAILED` and the running version stays up.
**Ports:** the security group needs 80 and 443 open to the internet (certificate and site) and 22 from your IP only.

### Default admin and the Data screen (CMS)
`ADMIN_PASSWORD` in `deploy/.env` is the default admin login, always available (the app refuses to start in prod without it). Sign in on the Staff tab as `admin` (or `ADMIN_USERNAME`): the admin sees every screen plus **Data**: all 20 tables and 4 views with row counts, status breakdowns, search and paging, and edits for a short list of contact fields only (driver name/phone/city, carrier contact, facility contacts). Appointments, slots, holds, shipments, ETAs, check-ins, rules and docks are read-only there: they change only through the booking code, so a click can never create a double booking. Every edit is compare-and-swap (409 if the row changed) and appended to `admin_audit.jsonl` next to the database (phones and emails masked). Not covered: deleting or adding rows, CSV export (phase two).

### Staff logins (warehouse, ops, admin): from the Data screen
Sign in as the default admin, open **Data**, and use the **Staff logins** panel: add a user (username, role, an initial password of 12+ characters), reset a password, disable or enable. Nothing to edit on the server. Users live in the `staff_users` table (migration `sql/004_staff_users.sql`, applied automatically at start; only salted hashes are stored); `scripts/reset_demo.py` keeps them across a demo reset. `ADMIN_PASSWORD` stays the permanent break-glass admin and is not in the table. Disabling stops new logins; a session already open lasts up to 8 hours. Every create, reset and disable is in `admin_audit.jsonl`.

### Staff logins from the server instead (optional fallback)
The Staff tab takes a username and password. `admin` can use every screen and action; `ops` handles hand-offs, fleet and sweeps (read-only on warehouse); `warehouse` confirms and rejects. Make one entry per person ON THE SERVER (the password is typed, not echoed, and only a salted hash is printed), then paste the entries, comma-separated, as `STAFF_ACCOUNTS=` in `deploy/.env` and run `./server_update.sh`:
```
cd ~/setuhaul/deploy
docker compose -f docker-compose.prod.yml run --rm --no-deps -it app python scripts/make_staff_user.py admin admin
docker compose -f docker-compose.prod.yml run --rm --no-deps -it app python scripts/make_staff_user.py ops1 ops
docker compose -f docker-compose.prod.yml run --rm --no-deps -it app python scripts/make_staff_user.py wh1 warehouse
```
Without `STAFF_ACCOUNTS` only the default admin can log in as staff. `WAREHOUSE_SECRET` / `OPS_SECRET` are legacy and unused (leave them out of `.env`). Rotate a password by making a new entry and replacing the old one. The `.env` hashes are not secrets you can reverse, but keep the file `chmod 600` anyway.

### Day to day
- **Redeploy by hand right now:** `cd ~/setuhaul/deploy && ./server_update.sh` (or `docker compose -f docker-compose.prod.yml pull app && docker compose -f docker-compose.prod.yml up -d`). Watch: `tail -f ~/deploy.log`. The database volume is kept.
- **Roll back:** find the good commit sha in GitHub (Actions run, or the package page), then on the server add one line to `deploy/.env`: `SETUHAUL_IMAGE=ghcr.io/padiyaryadav/setuhaul:<sha>` and run `./server_update.sh`. The cron keeps pulling that fixed tag, so it stays rolled back. To follow `main` again, delete that line. (Cron cannot undo a rollback, but a new push to `main` will not reach the server while the line is there.)
- **Login (OTP) code:** it does NOT appear in the logs: there is no SMS, a demo driver's 6-digit code is generated on demand (valid about 5 to 10 minutes): `docker compose -f docker-compose.prod.yml exec app python scripts/issue_token.py --otp DRV012`. Warehouse and ops use their secrets from `deploy/.env`. App logs: `docker compose -f docker-compose.prod.yml logs -f --tail=100 app`.
- **Reset the demo data** (before a rehearsal or the real demo; the demo clock restarts with the app):
  ```
  cd ~/setuhaul/deploy && C="docker compose -f docker-compose.prod.yml"
  $C stop app && $C run --rm --no-deps app python scripts/reset_demo.py --db /data/setuhaul_work.db --yes && $C up -d app
  ```
- **SQLite backup:** `deploy/backup_db.sh` (the cron line above) writes a consistent copy (SQLite online backup) to `~/setuhaul-backups/`, 14 days kept, one line in `~/backup.log`. It is on the SAME disk: copy it off the server (`scp`) before anything risky. Restore: `stop app`, `docker cp <file> $(docker compose -f docker-compose.prod.yml ps -aq app):/data/setuhaul_work.db`, `up -d app`.
- Limits unchanged: one instance, one SQLite file (competing drivers share one database), no failover.

## Older path: build on the server (t3.micro)
**What this is:** one small server running two containers: the app (FastAPI plus one SQLite file on a persistent volume) and Caddy (automatic HTTPS). Nothing in the repo or the image holds a secret; the three login secrets and the model key live in `deploy/.env` on the server only.
**What it is not:** Bedrock, AgentCore, Cognito or a shared database. Competing drivers must write to ONE database, so the honest design is one container with a volume. That is also the limit: one instance, no backups, no failover (`docs/decision-register.md`, assumptions).
**Cost:** a t3.micro, a 20 GiB volume and a public IPv4 address are billed per hour while they exist (the instance may be inside a free-tier allowance on a new account: check the Billing console). Set a budget alarm FIRST and tear everything down afterwards (section 9).

## What is already done in the repo, and what only you can do
| Done in the repo (no credentials needed) | You run (needs your AWS account, your GitHub, your keys) |
|---|---|
| `Dockerfile` (non-root, `/health` healthcheck, the volume at `/data`, no secret, `.env` excluded by `.dockerignore`) | create the budget alarm, the instance, the Elastic IP and the security group (section 1) |
| `deploy/docker-compose.yml` (app + Caddy, `SETUHAUL_ENV=prod`, `SETUHAUL_DEMO_START`, `SETUHAUL_RECONCILE=off`, secrets only from the environment, a missing secret stops `up` with a message, the app port is not published) | the commands in sections 2 to 6 on the server |
| `deploy/Caddyfile` (HTTPS, reverse proxy) and `deploy/env.server.example` (the names of the settings, no values) | choose a domain name and point it at the server (section 1) |
| `/health` endpoint, the prod start check, `scripts/reset_demo.py`, `scripts/issue_token.py` inside the image | the rehearsal and the teardown (sections 7 to 9) |
I did NOT ask for or read any AWS key, and nothing here has been run on AWS. The image builds locally (`docker build -t setuhaul:preptest .`); I could not run the container or the full stack myself (my shell is not allowed to start containers or servers), so the first `up` on your machine or on the server is the first real run: run section 0 below to check it before paying for a server.

## 0. Optional: try the stack on your own computer first (free, a few minutes)
Needs Docker Desktop installed and RUNNING, and ports 80 and 443 free (close any other web server; an old dev server on port 8000 is not the same thing and can stay or be stopped). One command, from the project folder:
```
bash deploy/local_try.sh
```
It creates `deploy/.env` with fresh random secrets (git-ignored), starts the app and Caddy, waits until the app is healthy, then PRINTS the address (`http://localhost/app`, plain HTTP, no certificate, so automated browsers and testers can open it) and the logins: a driver with a trip in progress, a driver with no trip (the 403 check), the warehouse secret and the ops secret. To try HTTPS locally instead: `bash deploy/local_try.sh --https` (a self-signed certificate: the browser warns, which is expected). The real certificate is only issued on the server with a real name (sections 1 to 5). The driver code lasts about 5 to 10 minutes: run the same command again for a new one. When finished: `bash deploy/local_stop.sh` (add `--wipe` to delete the data too).
Without a model key the chat answers "not available"; the screens, logins and sweeps work. The manual commands the script runs are in sections 4 to 6.

## 1. In the AWS console (you)
1. **Billing first:** Billing and Cost Management, Budgets, create a monthly budget of about 5 USD with an email alert.
2. **Region:** pick one close to you (for example Mumbai, ap-south-1) and keep it for everything below.
3. **Key pair:** EC2, Key pairs, create one (ed25519, `.pem`), save it as `~/.ssh/setuhaul.pem`, then `chmod 400 ~/.ssh/setuhaul.pem`.
4. **Security group** `setuhaul-sg`: inbound 22 from **My IP** only, 80 from anywhere (needed for the certificate), 443 from anywhere. No other inbound rule.
5. **Launch instance:** Ubuntu Server 24.04 LTS (x86_64), `t3.micro`, 20 GiB gp3, the key pair and `setuhaul-sg` above, public IP enabled.
6. **Elastic IP:** EC2, Elastic IPs, allocate and associate it to the instance (so the address survives a stop). Note it: `<ELASTIC_IP>`.
7. **A name for HTTPS:** either your own domain (an A record `demo.yourdomain.com` to `<ELASTIC_IP>`), or, with no domain, `<ELASTIC_IP with dashes>.nip.io` (for 3.110.4.5 use `3-110-4-5.sslip.io`, or `.nip.io`; both are free third-party DNS services that return the IP in the name, fine for a demo, but they are shared by many people and Let's Encrypt can rate-limit them: a real domain is the safe choice). This name is `SETUHAUL_DOMAIN` below. Wait a minute, then `nslookup <name>` should show `<ELASTIC_IP>`.

## 2. Install Docker on the server (you, over SSH)
```
ssh -i ~/.ssh/setuhaul.pem ubuntu@<ELASTIC_IP>
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 git
sudo usermod -aG docker ubuntu && exit            # log out so the group applies, then log in again
ssh -i ~/.ssh/setuhaul.pem ubuntu@<ELASTIC_IP>
docker compose version                            # must print a version
# the t3.micro has 1 GiB of memory: add swap so the image build cannot run out
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab      # keep the swap after a reboot
```

## 3. Get the code (you; the repository is private, so use a read-only deploy key)
On the server:
```
ssh-keygen -t ed25519 -f ~/.ssh/setuhaul_deploy -N "" -C setuhaul-deploy
cat ~/.ssh/setuhaul_deploy.pub                    # copy this line
```
On GitHub: the repository, Settings, Deploy keys, Add deploy key, paste it, leave "Allow write access" OFF. Back on the server:
```
GIT_SSH_COMMAND="ssh -i ~/.ssh/setuhaul_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new" git clone git@github.com:padiyarYadav/setuhaul.git
cd setuhaul && git config core.sshCommand "ssh -i ~/.ssh/setuhaul_deploy -o IdentitiesOnly=yes"
```

## 4. Secrets (you, on the server only)
```
cd ~/setuhaul/deploy
umask 077
{ echo "SETUHAUL_DOMAIN=<your name from step 1.7>"; echo "AUTH_SECRET=$(openssl rand -hex 24)"; echo "ADMIN_PASSWORD=$(openssl rand -hex 12)"; } > .env     # optional: STAFF_ACCOUNTS (see "Staff logins")
nano .env     # optional: add OPENROUTER_API_KEY=..., OPENROUTER_MODEL=..., OPENROUTER_NBA_MODEL=...  (one per line)
chmod 600 .env
```
The three secrets are random, different from each other, and exist only in this file. Never paste `.env` into a chat, a screenshot or a commit. `LLM_MAX_TOTAL_TOKENS` (default 200000) caps the model spend for the whole run; also keep a spend cap on the OpenRouter key.

## 5. Start (you)
```
cd ~/setuhaul
docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build
docker compose -f deploy/docker-compose.yml ps               # app (healthy), caddy running
curl -s https://<your name>/health                            # {"status":"ok","version":...}
```
Open `https://<your name>/app`. If the browser says the connection is not secure or never connects, the certificate failed: look at `docker compose -f deploy/docker-compose.yml logs caddy` (typical causes: ports 80 or 443 closed in the security group, the name does not point at the Elastic IP yet, or a shared nip.io/sslip.io name is rate-limited: switch to another name or a real domain). The first HTTPS request can take a few seconds while Caddy gets the certificate. If `up` stops with "set AUTH_SECRET in deploy/.env", a value is missing. The service REFUSES to start if `SETUHAUL_DEMO_START` is missing in prod; the compose file sets it, so you only meet this if you remove it.

## 6. Demo logins (you)
```
cd ~/setuhaul
docker compose -f deploy/docker-compose.yml exec app python scripts/issue_token.py --otp DRV012      # the 6-digit code, valid about 5 to 10 minutes
docker compose -f deploy/docker-compose.yml exec app python -c "import db;print(db.connect().execute(\"select phone from drivers where driver_id='DRV012'\").fetchone()[0])"
# staff (warehouse / ops / admin) log in on the Staff tab with the username and password you chose in "Staff logins"; passwords are never stored, only hashes
```
Driver login: that phone and that code. Warehouse and ops tabs: their secret. Drivers for the walkthrough are listed in `docs/demo-script.md`.

## 7. Before every rehearsal and before the real demo (you)
The demo clock anchors at the FIRST request after the app starts and runs at real speed; scene 3 must happen within about 15 minutes of it. So reset, restart, and only then open the first page:
```
cd ~/setuhaul
docker compose -f deploy/docker-compose.yml stop app
docker compose -f deploy/docker-compose.yml run --rm --no-deps app python scripts/reset_demo.py --db /data/setuhaul_work.db --yes
docker compose -f deploy/docker-compose.yml up -d app
```

## 8. Redeploy after a merge, logs, a quick restart (you)
```
cd ~/setuhaul && git pull && docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build     # the database volume is kept
docker compose -f deploy/docker-compose.yml logs -f --tail=100 app                                               # Ctrl-C to leave
docker compose -f deploy/docker-compose.yml restart app                                                          # restarts the demo clock; data stays
```

## 9. After the presentation: stop paying (you)
1. **Stop the stack:** `docker compose -f deploy/docker-compose.yml down` keeps the data and certificate volumes; `down -v` deletes them.
2. **Cheapest pause:** in the console, Instance state, Stop. The instance stops billing, but the 20 GiB volume and the Elastic IP still bill while they exist.
3. **Full teardown (nothing left to bill):** terminate the instance (the root volume goes with it), release the Elastic IP, delete the security group `setuhaul-sg` and the key pair, then delete the GitHub deploy key (repository, Settings, Deploy keys). Rotate or delete the OpenRouter key if you want it gone.
4. **Check:** Billing and Cost Management the next day: no running instance, no Elastic IP, no volume. A STOPPED instance still bills its volume and its Elastic IP. Make sure the budget alarm email still works until the bill is zero.
5. **Do not publish the app port or set `trusted_proxies` in the Caddyfile:** the login lockouts rely on Caddy replacing the client's X-Forwarded-For header (see the note in `deploy/docker-compose.yml`).

## Notes and limits
- `FORWARDED_ALLOW_IPS=*` is safe here only because the app container publishes no port (only Caddy can reach it) AND the Caddyfile does not set `trusted_proxies` (Caddy then replaces a client-supplied X-Forwarded-For with the real peer address). The login lockouts depend on that address.
- One instance and one SQLite file on one volume: no backups, no failover. The race tests prove one winner on one server, not across servers.
- HTTPS needs ports 80 and 443 open and the name resolving to the Elastic IP; the certificate is renewed by Caddy and kept in the `caddy-data` volume.
- The security group allows SSH from your IP only: if your IP changes, update the rule.
- Secrets in the environment are visible to anyone with shell access to the server and to `docker inspect`; the plan on AWS (SSM Parameter Store) is in `docs/security-and-data-handling.md`.
