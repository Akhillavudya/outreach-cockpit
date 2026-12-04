# The cockpit and the lead generator in one image.
#
# One process, not two: `npm run build` writes the UI into cockpit/static/ and
# uvicorn serves it alongside the API, so there is no Vite here. The scraper is
# not a second service either - cockpit/runner.py spawns `python run.py` as a
# subprocess, which means Chromium has to live in this same image.
#
# Built from python:slim rather than the official Playwright image so the
# browser always matches the pinned playwright in requirements.txt, and so the
# same Dockerfile builds on arm64 (Oracle's Ampere instances) and on x86.

# -- the UI ----------------------------------------------------------------
# Baked into the image so a machine that has never had Node on it can still
# serve the built app. Vite writes to ../cockpit/static, so that directory has
# to exist before the build runs.
FROM node:20-slim AS ui

WORKDIR /build/ui
COPY ui/package.json ui/package-lock.json ./
RUN npm ci

COPY ui/ ./
RUN mkdir -p /build/cockpit && npm run build


# -- the app ---------------------------------------------------------------
FROM python:3.11-slim AS app

# Asia/Kolkata, not UTC. config.work_day() rolls the outreach day over at 5am
# local time, and every clock in the send loop, the cap and the dashboard reads
# it - a container on UTC would cut each evening's sitting in half.
#
# pip's default read timeout is 15 seconds, which the 48MB playwright wheel
# does not survive on a domestic connection that stalls mid-download - the
# build then fails after ten minutes of otherwise-fine work.
ENV TZ=Asia/Kolkata \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=10 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# --with-deps pulls the ~40 shared libraries headless Chromium needs. Installed
# to a path outside /app on purpose: /app is where the repo gets mounted, and a
# browser under it would vanish the moment it was.
RUN playwright install --with-deps chromium && \
    rm -rf /var/lib/apt/lists/*

COPY . .
COPY --from=ui /build/cockpit/static ./cockpit/static
# The copy the entrypoint restores from when /app is a bind mount of a checkout
# that was never built.
RUN cp -r ./cockpit/static /opt/ui-static

# Chromium refuses to run as root without --no-sandbox, and src/ is not ours to
# change, so the app runs as a normal user. UID 1000 matches the first login
# user on an Oracle Linux / Ubuntu instance, so a bind-mounted checkout is
# writable without chown; override with `user:` in compose if yours differs.
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

RUN useradd --uid 1000 --create-home --shell /bin/bash app && \
    chown -R app:app /app /opt/ui-static
USER app

EXPOSE 8000

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["uvicorn", "cockpit.app:app", "--host", "0.0.0.0", "--port", "8000"]
