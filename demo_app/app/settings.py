import os

DATABASE_URL = os.environ["DATABASE_URL"]          # fault: missing_env removes it
REDIS_URL = os.environ.get("REDIS_URL", "redis://orders-redis:6379/0")
SLOW_MS = int(os.environ.get("SLOW_MS", "0"))       # fault: slow_endpoint
LEAK_MB = int(os.environ.get("LEAK_MB", "0"))       # fault: oom
STARTUP_SLEEP = int(os.environ.get("STARTUP_SLEEP", "0"))  # fault: crashloop
