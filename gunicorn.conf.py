"""
Gunicorn config for running the Network Map app in production.

IMPORTANT - why workers=1:
This app's "database" is a set of flat JSON files under data/, protected
by a single `threading.Lock` in app.py. That lock only coordinates
between threads inside ONE process - it does nothing to prevent two
separate worker processes from reading/writing the same JSON file at the
same time, which can corrupt data (e.g. two workers both read nodes.json,
each add a different node, then each overwrite the file with their own
version - one node silently disappears).

Concurrency here comes from threads (via the gthread worker class)
instead of multiple processes, which is safe with the existing lock and
still gives the app plenty of headroom for this kind of low-traffic,
internal network-mapping tool. If you outgrow this (many simultaneous
editors, need horizontal scaling across machines), migrate the storage
layer to a real database with proper locking/transactions first - don't
just raise `workers` here.
"""
import os

bind = f"0.0.0.0:{os.environ.get('MAP_PORT', '5000')}"

workers = 1
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", "8"))

timeout = int(os.environ.get("GUNICORN_TIMEOUT", "60"))
graceful_timeout = 30
keepalive = 5

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")

# Recycle workers periodically as routine hygiene against slow memory
# growth over long uptimes; jitter avoids every worker restarting at once
# (moot at workers=1, but harmless and keeps this config correct if that
# ever changes).
max_requests = 1000
max_requests_jitter = 100
