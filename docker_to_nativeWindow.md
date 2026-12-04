# LeadGenerator: move from Docker to native Windows

Status (2026-10-01): Native manual startup is implemented and verified. The
original data was backed up at `backups/native-migration-20260930-185729`.
Python 3.11.16 is installed in `.python/`, the app dependencies are in `.venv/`,
and Playwright Chromium is installed for this Windows account. The launcher,
dashboard, API, browser launch, and restart checks passed; all 2,221 original
lead rows matched the backup after restart. Intentional scraping, AI generation,
and shutting down the old Docker container remain to be verified. Docker's
engine was unavailable during implementation, so do not run both modes when it
is started again. No automatic startup task was configured.

## Intended result

Run LeadGenerator directly with Windows Python and open http://localhost:8000. After the steps below are implemented and verified, LeadGenerator will not require Docker Desktop, a Docker engine, or a running container.

Keep the existing application, interface, SQLite database, configuration, API keys, and Excel outputs. Changes save to files on this PC. Stopping the server and starting it the next day preserves saved data. No scraping or background work happens while the application is stopped or the PC is asleep/off; starting it again does not automatically collect fresh leads.

This guide applies ONLY to Lead Generator. Outreach_AI and the other projects have separate dependencies. Completing this guide does not make it safe to uninstall Docker for those systems.

## What replaces Docker

| Current Docker responsibility | Native Windows replacement |
| --- | --- |
| Python runtime and requirements | Python 3.11 and a project-local `.venv` |
| Playwright Chromium inside the image | Chromium installed by the virtual environment's Playwright |
| Built frontend | Existing `cockpit/static`, rebuilt with Node.js when needed |
| Container entrypoint directory creation and migration | Native startup script performing the same steps |
| Uvicorn on port 8000 | The same Uvicorn application running on Windows |
| Container restart policy | Manual launcher, or optional Windows Task Scheduler |
| Container timezone | Windows local timezone set to India Standard Time |

No database server installation is needed: this project uses SQLite. Its Compose file mounts the project folder at `/app`, so `data/leads.db` and `output/` already live outside the container. Existing runner code includes Windows subprocess handling.

## 1. Prerequisites and preparation

- Install Python 3.11 with the Windows Python launcher (`py`). This matches the Docker image's Python major/minor version.
- Node.js and npm are needed only if rebuilding the frontend. Use an installed version compatible with `ui/package.json` and its lockfile.
- Keep the current `.env` and `config.yaml`; do not replace them with examples. Internet access and existing external API credentials remain necessary for scraping and AI features.
- Ensure this OneDrive project folder is available offline ("Always keep on this device"). Do not use OneDrive as a live database-sharing mechanism between PCs.
- Check Windows Settings > Time & language > Date & time: use the India timezone to preserve existing daily cutoffs. The application uses the system's local clock; setting Docker's `TZ` variable alone does not configure Windows time.

Open PowerShell and enter the project:

```powershell
Set-Location -LiteralPath 'C:\Users\91888\OneDrive\Desktop\New systems\Lead Generator'
py -3.11 --version
Get-TimeZone
```

All following commands assume this folder unless stated otherwise. If the folder moves, update the path and any scheduled task. Recreate the virtual environment after moving it.

## 2. Stop LeadGenerator and back up its files

Let active scraping finish or cancel it through the UI first. Close any generated Excel workbook. Stop only this project's container while Docker is still available:

```powershell
docker compose stop cockpit
```

Do not stop other projects. Do not run `docker compose down -v`, delete volumes, uninstall Docker, or delete this project's data during migration.

With LeadGenerator stopped, copy the complete `data` directory (including any SQLite sidecar files), `output`, `.env`, `config.yaml`, and built frontend. Keep this backup private because it contains credentials and business data.

```powershell
$migrationBackup = Join-Path $PWD.Path ('backups\native-migration-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $migrationBackup -ErrorAction Stop | Out-Null
foreach ($item in @('data', 'output', '.env', 'config.yaml', 'cockpit\static')) {
    if (Test-Path -LiteralPath $item) {
        Copy-Item -LiteralPath $item -Destination $migrationBackup -Recurse -ErrorAction Stop
    }
}
Write-Output "Backup created: $migrationBackup"
```

Verify the backup contains `data\leads.db`, the configuration, and your outputs before continuing. Preserve the original folder and database; do not initialize a fresh empty database over them.

## 3. Install the native Python environment and browser

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

On this PC, `py -3.11` was unavailable. Python 3.11 was installed into
`.python/` with `uv python install 3.11 --install-dir .python --no-bin
--no-registry`, and that installation's `python.exe -m venv .venv` created
the environment. The normal daily launcher only uses `.venv` and does not
require `py` or `uv`.

Run each command separately and stop if it fails. Calling the virtual environment's Python explicitly avoids activation and PowerShell execution-policy issues.

Install the browser under the same Windows account that will run the application. Do not carry over Docker-only values such as `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`. Leave `COCKPIT_DB`, `COCKPIT_DONOTCALL`, and `COCKPIT_CLIENTS` unset unless you deliberately need alternate files; defaults preserve the existing shared data paths.

## 4. Ensure the frontend exists

Check:

```powershell
Test-Path -LiteralPath '.\cockpit\static\index.html'
Test-Path -LiteralPath '.\cockpit\static\assets'
```

Both should exist. They were present during the initial audit. If the current build works, daily operation does not need npm or a Vite server.

If assets are missing or the UI source changes, build them:

```powershell
Push-Location .\ui
npm.cmd ci
npm.cmd run build
Pop-Location
```

Stop and fix any failed install/build before proceeding. The build writes to `cockpit/static`, which FastAPI serves. Do not use `npm run dev` as the normal daily launcher.

## 5. Implement a native launcher

Create `start-native.cmd` in the Lead Generator folder with this content:

```bat
@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUNBUFFERED=1"

if not exist ".venv\Scripts\python.exe" (
    echo Missing Python environment. Complete the native setup first.
    exit /b 1
)
if not exist "data\leads.db" (
    echo Existing database not found. Check the project folder before continuing.
    exit /b 1
)
if not exist "cockpit\static\index.html" (
    echo Frontend missing. Build the ui folder first.
    exit /b 1
)

for %%D in ("data\runs" "data\cache" "output" "backups\config") do (
    if not exist "%%~D" mkdir "%%~D"
    if not exist "%%~D" exit /b 1
)

".venv\Scripts\python.exe" -m cockpit.migrate
if errorlevel 1 exit /b 1

".venv\Scripts\python.exe" -m uvicorn cockpit.app:app --host 127.0.0.1 --port 8000
exit /b %errorlevel%
```

This replaces the Docker entrypoint: it creates required directories, runs the existing idempotent schema migration, then serves the app. It does not reset the database. The process stays attached to the terminal so startup errors remain visible.

Use one server process, without `--reload` or multiple workers, for normal operation. The app tracks active scraping runs in process memory.

The binding above allows access from this PC. If you currently access it from another device, retaining that access requires a deliberate network binding change (such as `0.0.0.0`) and suitable private-network/firewall configuration. This app has no login; do not expose it publicly.

## 6. Start and use it daily

From PowerShell in the project folder:

```powershell
.\start-native.cmd
```

Open http://localhost:8000. The server should print its startup address. Keep the terminal running while using the app. A shortcut to `start-native.cmd` is also sufficient for manual startup.

To stop: finish/cancel active scraping, then press Ctrl+C in the server terminal. To use it tomorrow: run the same launcher and open the same address. Existing changes remain in `data/leads.db`, CSV files, configuration, and Excel outputs.

Do not launch the Docker version and native version together: they would compete for port 8000 and share the same database and run state.

## 7. Optional automatic startup

After manual operation passes verification, create a Windows Task Scheduler task:

- Account: the same Windows account used to install Python dependencies and Playwright Chromium.
- Trigger: at that user's logon.
- Program: `C:\Windows\System32\cmd.exe`.
- Arguments: `/c ""C:\Users\91888\OneDrive\Desktop\New systems\Lead Generator\start-native.cmd""`.
- Start in: `C:\Users\91888\OneDrive\Desktop\New systems\Lead Generator`.
- Multiple instances: do not start a new instance if already running.
- Disable a fixed task runtime limit if you want it to stay available all day; configure battery conditions to match your intended laptop use.

Test the task manually, then test a sign-out/sign-in cycle. For an unattended/background task, add stdout/stderr logging to a project log file before relying on it. Do not run a second manual server while the task is running.

## 8. Verification required before declaring migration complete

Keep `outreach-cockpit` stopped throughout these checks:

1. Start the native launcher and confirm there are no migration errors.
2. Open the dashboard and confirm existing leads, history, settings, and Excel outputs are present.
3. Check the health/meta endpoint from another PowerShell window:

   ```powershell
   Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/meta'
   ```

4. Make a small reversible change through the UI, restart the native server, and verify the change persists. Revert the test change if appropriate.
5. Run one small intentional scrape and verify browser startup, progress, saved leads, and Excel output. Also verify cancellation if you normally use it. This step makes network requests and can change data; use a small test you actually want.
6. Verify AI generation with existing credentials if used daily; this may consume API quota. Do not send messages solely to test the migration.
7. Check that daily counts/time cutoffs match the India timezone and existing configuration.
8. Verify `data/leads.db` is the original project database, not a new database in another directory.
9. If automatic startup was configured, verify it after signing back in, including a small browser operation under the scheduled task's account.

The decisive final test is starting and using LeadGenerator with Docker Desktop fully exited. Schedule that test when stopping Docker will not interrupt Outreach_AI or another project. LeadGenerator's native process should continue to work independently.

Only claim migration complete after these checks pass. Running `pip install` alone is not proof that scraping, persistence, and daily startup work.

## 9. Docker cleanup and rollback

After successful testing, prevent the old LeadGenerator container from restarting alongside the native app. While Docker is available, run from this project's folder:

```powershell
docker compose down
```

This removes this project's container/network; the bind-mounted project data stays in its folder. Do not add `-v`. Docker configuration files may remain as optional deployment references; native startup must not call them.

Uninstalling Docker is a separate machine-wide decision. First handle the other projects' dependencies, especially Outreach_AI's local PostgreSQL database. This guide removes only LeadGenerator's Docker dependency.

If native operation fails before Docker removal:

1. Stop the native server and disable its scheduled task if one was created.
2. With Docker available, run `docker compose up -d cockpit` from this folder.
3. Confirm the existing app is accessible again at http://localhost:8000.

Both versions use the same project data, so ordinary rollback does not require copying the backup over your newer records. Restore a backup only for actual data recovery, with every app process stopped and after preserving the current files; restoration discards changes made since that backup.

## Implementation deliverables

- A working project-local Python environment and native Chromium installation.
- Existing data/configuration preserved and backed up.
- Existing or rebuilt frontend available in `cockpit/static`.
- `start-native.cmd` implemented and verified, with optional scheduled startup.
- Docker-free dashboard, scraping, AI, persistence, and restart checks completed.
- Old LeadGenerator container stopped/removed to avoid duplicate startup.
- README/DEPLOY instructions updated to make native Windows the daily workflow.

No rewrite of the application or conversion of its SQLite database is expected for this migration. Fix any Windows-specific issue exposed by verification before removing the fallback.
