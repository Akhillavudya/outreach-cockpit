#!/bin/sh
# Three things that have to be true before uvicorn starts, none of which the
# image can guarantee on its own because /app is a bind mount of your checkout.
set -e

# 1. The directories both programs write into. A fresh clone has no data/runs
#    or backups/, and the first scrape would fail on the log file rather than
#    on anything interesting.
mkdir -p data/runs data/cache output backups/config

# 2. The built UI. If the checkout was never built - which is the normal case
#    on a machine that has never had Node on it - restore the copy baked into
#    the image. Never overwrites a build that is already there, so `npm run
#    build` on the host still wins.
if [ ! -f cockpit/static/index.html ] && [ -d /opt/ui-static ]; then
    echo "  restoring the UI built into this image -> cockpit/static/"
    mkdir -p cockpit/static
    cp -r /opt/ui-static/. cockpit/static/
fi

# 3. The schema. Idempotent, and it prints proof that the leads table still has
#    its 21 columns afterwards, so a container that starts is a container whose
#    database is the shape the app expects.
python -m cockpit.migrate

exec "$@"
