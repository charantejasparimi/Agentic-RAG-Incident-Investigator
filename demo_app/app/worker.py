"""Redis-list worker: pops order ids and logs them."""
import logging
import time

import redis

from app import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("worker")

if __name__ == "__main__":
    r = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2)
    log.info("worker started, queue=orders")
    while True:
        try:
            item = r.blpop("orders", timeout=5)
            if item:
                log.info("processed order %s", item[1].decode())
        except redis.exceptions.ConnectionError as e:
            log.error("worker poll failed\n%s: %s", type(e).__module__ + "." + type(e).__name__, e)
            time.sleep(5)
