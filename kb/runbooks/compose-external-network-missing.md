# docker compose: external network missing

## Symptoms
- `network backend-network declared as external, but could not be found`.

## Where to look
- `jenkins_console` deploy stage; `docker network ls` on the host.

## Confirm
- The network was removed (e.g. by a prune or host rebuild).

## Fix
- `docker network create backend-network`, then `docker compose up -d`.

## Prevention
- Create the network idempotently in the deploy script before `compose up`.
