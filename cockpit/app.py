"""The cockpit: FastAPI serving the API and the built UI.

    uvicorn cockpit.app:app --reload        # production shape, one command
    cd ui && npm run dev                    # while building the frontend

In dev, Vite serves the UI on :5173 and proxies /api here. In production
there is no Vite: `npm run build` writes into cockpit/static/ and this
serves those files, so deployment stays one process.

Routers live in cockpit/api/. This file wires them up and decides what to do
with a URL that isn't an API call - which, for a single-page app, means
handing back index.html and letting the router in the browser sort it out.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import outreach, runner
from .api import ROUTERS
from .config import STATIC
from .db import connect

INDEX = os.path.join(STATIC, "index.html")
ASSETS = os.path.join(STATIC, "assets")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Two things that are only true until something ages them.

    A `running` row left over from a previous process is a lie, and it would
    block every future run on a preflight that can never clear.

    And the ageing sweep - cold leads, lapsed follow-ups, days you planned and
    never worked - used to run only when the queue was built, which meant it
    ran only if you opened the Send page. Come back after a week away and the
    pipeline looked exactly as you left it, overdue follow-ups included. Both
    happen before the first request is served.
    """
    orphans = runner.reconcile_orphans()
    if orphans:
        print(f"  closed out {orphans} run(s) left open by a previous restart")

    # Best-effort: a database that can't be swept is not a reason the server
    # won't start. The next queue build runs the same sweep anyway.
    try:
        db = connect()
        try:
            aged = outreach.sweep(db)
        finally:
            db.close()
        if any(aged.values()):
            print("  swept: " + ", ".join(f"{v} {k}" for k, v in aged.items() if v))
    except Exception as exc:                            # noqa: BLE001
        print(f"  startup sweep skipped: {exc}")

    yield


app = FastAPI(title="Outreach Cockpit", version="0.3.0", lifespan=lifespan)

for router in ROUTERS:
    app.include_router(router)

# Hashed filenames, so they can be cached hard. Mounted only if the UI has
# been built - a missing directory would otherwise fail at import time and
# take the API down with it.
if os.path.isdir(ASSETS):
    app.mount("/assets", StaticFiles(directory=ASSETS), name="assets")


NOT_BUILT = """<!doctype html><meta charset="utf-8">
<title>Outreach Cockpit - UI not built</title>
<style>body{font:16px/1.6 system-ui,sans-serif;background:#0f1319;color:#e8ecf2;
padding:3rem 1.5rem;max-width:38rem;margin:0 auto}code{background:#1a1f28;
padding:.15rem .4rem;border-radius:4px}a{color:#4ade80}</style>
<h1>The UI hasn't been built yet</h1>
<p>The API is up. To build the frontend into <code>cockpit/static/</code>:</p>
<pre><code>cd ui
npm install
npm run build</code></pre>
<p>Then reload. Meanwhile the API is browsable at
<a href="/docs">/docs</a>.</p>"""


# response_model=None: the return type is a union of Response classes, and
# without this FastAPI tries to build a Pydantic model out of it and fails.
@app.get("/{path:path}", include_in_schema=False, response_model=None)
def spa(path: str) -> FileResponse | HTMLResponse:
    """Serve the built app, and let the browser's router handle deep links.

    A request for /leads/shillong is a page in the SPA, not a file, so it gets
    index.html. A request for a file that genuinely doesn't exist under an
    asset-looking path gets a 404 instead of an HTML page, because silently
    returning markup where a script was expected is how you end up debugging
    "Unexpected token '<'" for an hour.
    """
    if not os.path.exists(INDEX):
        return HTMLResponse(NOT_BUILT, status_code=503)

    candidate = os.path.normpath(os.path.join(STATIC, path))
    if path and candidate.startswith(STATIC) and os.path.isfile(candidate):
        return FileResponse(candidate)

    if os.path.splitext(path)[1]:          # asked for a file, not a page
        raise HTTPException(404, f"No such file: {path}")

    return FileResponse(INDEX, media_type="text/html")
