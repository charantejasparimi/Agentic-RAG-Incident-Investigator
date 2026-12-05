# Redis / queue unreachable

## Symptoms
- Worker stops processing; queue-depth or "jobs pending" alert fires; API endpoints that enqueue time out.
- `redis.exceptions.ConnectionError: Error 111 connecting to redis:6379. Connection refused.`
- `Error -2 connecting to redis-cache:6379. Name or service not known.` (wrong hostname / not on the same network).

## Where to look
- `container_logs` of the worker and the api; `container_inspect` of the redis container (is it running? which network?).
- Recent changes to `REDIS_URL` or the compose network.

## Confirm
- The host in the error matches `REDIS_URL`; the redis container is missing, stopped, or on another network.

## Fix
- Correct `REDIS_URL` or attach redis to the external network used by the app; restart the worker.

## Prevention
- Healthcheck on redis; `depends_on: condition: service_healthy`; alert on worker heartbeat.
