"""HTTP routers. Thin by design.

A router's job is to validate input, call one function, and shape the reply.
Anything that decides something - which leads are worth today, what a status
transition means, how a scrape is supervised - belongs in the modules beside
this package, where it can be tested without standing up a server.

`app.py` mounts whatever `ROUTERS` lists, so adding a router is one import.
"""

from __future__ import annotations

from . import (calls, leads, meta, notes, places, queue, replies, runs,
               stats)

ROUTERS = (meta.router, stats.router, leads.router, runs.router, places.router,
           queue.router, replies.router, calls.router, notes.router)

__all__ = ["ROUTERS"]
