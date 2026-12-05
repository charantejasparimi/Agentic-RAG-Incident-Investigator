# SyntaxError / ImportError when the app starts

## Symptoms
- Jenkins is green (tests didn't import the broken module) but the service goes down right after deploy.
- Logs: `File "/app/app/reports.py", line 12` ... `SyntaxError: invalid syntax`.
- `ModuleNotFoundError: No module named 'x'` (dependency missing from requirements).

## Where to look
- `container_logs` of the service (traceback at start), `git_recent_commits` for the file in the traceback.

## Confirm
- The file/line in the traceback was changed in the deployed commit.

## Fix
- Fix the code and redeploy, or roll back to the previous image tag.

## Prevention
- `python -m compileall app` and an import smoke test (`python -c "import app.main"`) in CI.
