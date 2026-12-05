# Jenkins SSH or registry login failure

## Symptoms
- Deploy stage: `Permission denied (publickey)` or `Host key verification failed` from ssh/scp.
- `Error response from daemon: Get "https://registry-1.docker.io/v2/": unauthorized: incorrect username or password`.

## Where to look
- `jenkins_console` deploy stage around the `ssh`/`docker login` lines.

## Confirm
- The failing command is ssh/scp or docker login, not the container start.

## Fix
- Rotate/re-add the SSH key or registry token in Jenkins credentials; check expiry.

## Prevention
- Use access tokens with expiry reminders; test credentials in a scheduled job.
