# Running LeadGenerator on Windows

## Native Windows: normal daily use

Keep the existing `data/leads.db`, `output/`, `.env`, `config.yaml`, and
`cockpit/static/` in this project folder. Set Windows to India Standard Time.
On the first migration, stop only the LeadGenerator container and make a
verified backup before running any migration. The complete preparation and
verification sequence is in [docker_to_nativeWindow.md](docker_to_nativeWindow.md).

Install Python 3.11, then from this folder in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\start-native.cmd
```

If Python 3.11 is installed in this project's `.python/` folder, use that
`python.exe -m venv .venv` instead of `py -3.11 -m venv .venv`. Open
<http://localhost:8000>. Keep the terminal open while using the app. Finish or
cancel active scrapes before pressing Ctrl+C. Run `start-native.cmd` again the
next day; saved leads, configuration, and Excel files remain on disk.

The launcher checks that the database and built UI exist, creates writable
folders, runs `cockpit.migrate`, and starts a single Uvicorn process bound to
this PC. Do not start Docker's `cockpit` container at the same time. If the
frontend is absent or its source changes, run `npm.cmd ci` and
`npm.cmd run build` from `ui/` before launching.

After manual verification, an optional Task Scheduler task can run
`C:\Windows\System32\cmd.exe` at logon with arguments
`/c ""C:\Users\91888\OneDrive\Desktop\New systems\Lead Generator\start-native.cmd""`
and this project folder as **Start in**. Use the same Windows account that
installed Playwright Chromium; set multiple instances to **Do not start a new
instance**. Add log capture before relying on unattended operation. Nothing
scrapes while the PC is off or the server is stopped.

If native startup fails, stop the native server and use
`docker compose up -d cockpit` while Docker is available. Both modes use the
same project files, so preserve newer records instead of restoring the backup
unless data recovery is actually required. Once native use is verified, use
`docker compose down` without `-v` to remove this project's old container.
Other projects may still depend on Docker.

## Docker deployment (optional)

## First, the thing that makes this smaller than it looks

**There was never a second server to start.** `npm run dev` is for editing the
UI; it is not part of running the app. `npm run build` compiled the frontend
into `cockpit/static/`, and `cockpit/app.py` serves those files next to the
API. One process, one port:

```bash
uvicorn cockpit.app:app --host 0.0.0.0 --port 8000
```

Everything below is about making that one process start on its own.

---

## The container

```bash
docker compose up -d --build     # first time, and after a code change
docker compose logs -f           # what the server is saying
docker compose down              # stop it
```

Then open <http://localhost:8000>.

`restart: unless-stopped` is what brings it back by itself. On Windows that
means when Docker Desktop starts — turn on **Settings → General → Start Docker
Desktop when you sign in**, and there is nothing left to do at boot. On a Linux
server it means when the docker service starts, which is at boot.

### What is in the image and what is not

The image is the runtime: Python, the dependencies, and headless Chromium
(~2 GB, mostly the browser). Your **checkout is bind-mounted at `/app`**, so
the code, `config.yaml`, `data/leads.db` and `output/*.xlsx` all stay real
files on the host. That is deliberate, and three separate things depend on it:

- `cockpit/places.py` rewrites `config.yaml` with `os.replace()`, which fails
  across a single-file mount — the file has to live in a mounted *directory*.
- `cockpit/runner.py` shells out to `python run.py` **in that directory**.
- `output/*.xlsx` is a file you open in Excel. The roundtrip that
  `tests/test_roundtrip.py` guards — you type into the workbook, the next run
  merges your edits back — only works if the workbook is somewhere you can
  reach it.

So updating the app is `git pull` + `docker compose restart`; only a change to
`requirements.txt` or the UI needs `--build`.

The container also runs `python -m cockpit.migrate` on every start (idempotent,
prints proof that `leads` still has its 22 columns), and restores the UI baked
into the image if `cockpit/static/` is empty — so a machine that has never had
Node on it still serves the built app.

### Two settings that are load-bearing

- **`TZ=Asia/Kolkata`.** A container defaults to UTC, and `config.work_day()`
  rolls the outreach day over at 5am *local*. On UTC every evening's sitting
  would be cut in half and the daily cap would reset mid-session.
- **`ipc: host` and `seccomp:unconfined`.** Chromium's sandbox needs namespaces
  Docker's default profile blocks, and more than the default 64 MB of
  `/dev/shm`. The app runs as UID 1000, not root, because Chromium refuses to
  run as root without `--no-sandbox` and `src/` is not ours to change.

## Letting your friend in

**The cockpit has no login.** Anything that can reach port 8000 can read every
lead and every phone number, spend your Gemini quota, mark messages sent, and
edit `config.yaml`. Decide how they reach it before you open anything:

| How | What it costs | Good for |
|---|---|---|
| **Tailscale** (recommended) | free, install on both machines | they get a private address that works from anywhere, no port opened to the internet, survives your IP changing |
| Same wifi | nothing | they open `http://<your-laptop-ip>:8000`; anyone else on that wifi can too |
| Public IP + firewall rule | a static IP at their end you have to keep updating | nothing, really — this is the option that goes wrong |

If it ever does go on a public address, put Caddy or nginx in front of it with
basic auth and TLS first. That is an afternoon, not a line of config.

---

## Oracle Cloud

Short answer: **yes, it deploys, and the image builds on Ampere ARM** — but
read the three catches below before you move the whole thing up there, because
one of them decides whether the *generator* half still works at all.

### The instance

| | |
|---|---|
| Shape | **VM.Standard.A1.Flex** (Ampere, ARM) — Always Free |
| Size | **2 OCPU / 12 GB RAM** (of the free 4 OCPU / 24 GB, so you keep room for a second VM) |
| Image | **Canonical Ubuntu 24.04**, aarch64 |
| Boot volume | 50 GB (free allowance is 200 GB total) |

**Not** `VM.Standard.E2.1.Micro`. It is Always Free too, but it has 1 GB of RAM
and a headless Chromium sweeping Google Maps will use most of that on its own.
It will die mid-scrape, and it will look like a bug in the scraper.

ARM is the right pick here anyway: the Dockerfile builds from `python:3.11-slim`
(multi-arch) and installs Chromium with `playwright install --with-deps`, which
publishes arm64 builds. **I built and smoke-tested this image on x86 only** —
the arm64 build is the same recipe but I have not run it, so build it on the
instance and watch that step rather than assuming.

### Setting it up

```bash
# on the instance
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker $USER && newgrp docker
sudo systemctl enable --now docker          # this is what makes it boot-start

git clone <your repo> lead-generator && cd lead-generator
# bring up your own .env (GEMINI_API_KEY) and data/leads.db by scp
docker compose up -d --build
```

The Ubuntu images Oracle ships have their own iptables rules on top of the
cloud security list, so opening a port is two steps, not one:

```bash
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 8000 -j ACCEPT
sudo netfilter-persistent save
```

…plus an ingress rule in the VCN security list. Skip both if you use Tailscale,
which is the better answer for an app with no login.

`id -u` on that instance should say 1000, which is what the container runs as.
If it doesn't, put `APP_UID=` and `APP_GID=` in `.env` or the bind-mounted
checkout won't be writable.

### The three catches

**1. Google will treat a cloud IP differently.** The scraper drives real
Chromium against Google Maps. From your home connection that reads as a person;
from an Oracle datacenter range it reads as a datacenter, and Maps answers with
consent walls and CAPTCHAs far sooner. The cockpit is unaffected — it only
talks to your database and to Gemini. Test with one small city before you
assume the Generate page still works up there.

**2. The Excel call sheet stops being a local file.** `output/<city>.xlsx` is
the point of the generator, and the roundtrip depends on you editing that
workbook in place. On a server it lives on the server; you would be scping it
down and back up, and the "is the workbook open in Excel" preflight can no
longer see your Excel.

**3. One database, one truth.** Both halves write `data/leads.db`. Running the
generator on your laptop *and* the cockpit in the cloud means two copies of
that file, and there is no sync — whichever one you edited last silently wins.
If you split them, pick one home for the database and have the other end talk
to it, don't copy it back and forth.

### So what I'd actually do

Given catches 1 and 2, the honest recommendation is:

- **Now:** keep it on your laptop and start the native Windows launcher when
  you need it. Scraping keeps working from a residential IP and the workbooks
  stay in a folder you can open. The default launcher serves only this PC;
  access from another device requires a deliberate private-network binding.
- **Move to Oracle when** you need it reachable while the laptop is off or
  asleep. At that point put the **cockpit** there and keep **scraping on the
  laptop**, with the cloud instance holding the one copy of `leads.db`.
- **Whole thing on Oracle** is fine if you mostly do outreach and rarely
  scrape — but expect to fight catch 1 the first time you press Generate.
