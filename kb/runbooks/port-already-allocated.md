# Port already allocated on deploy

## Symptoms
- Deploy stage: `Error response from daemon: driver failed programming external connectivity on endpoint orders-api: Bind for 0.0.0.0:8000 failed: port is already allocated`.
- `listen tcp 0.0.0.0:8000: bind: address already in use`.

## Where to look
- `jenkins_console` deploy stage output; `container_list` / `container_inspect` to find which container holds the port.

## Confirm
- Another container (old version with a different name, a debug container) or host process publishes the same host port.

## Fix
- Stop/remove the container holding the port (`docker ps --format '{{.Names}} {{.Ports}}'`), or change the host port mapping.

## Prevention
- Fixed `container_name` + `docker compose down` before `up`; don't start ad-hoc containers on service ports.
