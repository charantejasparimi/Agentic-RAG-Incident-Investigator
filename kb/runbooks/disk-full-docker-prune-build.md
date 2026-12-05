# Disk full on build agent or host

## Symptoms
- Jenkins `docker build` fails: `failed to copy files: ... no space left on device`.
- `write /var/lib/docker/tmp/...: no space left on device` during image pull or extract.
- Postgres: `could not extend file ... No space left on device`.

## Where to look
- `jenkins_console` for the failing stage; host disk metrics (`node_filesystem_avail_bytes`).

## Confirm
- The error text says no space left; disk usage graph at ~100%.

## Fix
- `docker system df`, `docker builder prune -f`, remove old images/workspaces; grow the volume.
- Note: `docker system prune -af` in a deploy script frees space but also deletes rollback images.

## Prevention
- Alert at 85% disk; scheduled builder-cache prune; keep N previous tags instead of pruning everything.
