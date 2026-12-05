# Dependency resolution failure during image build

## Symptoms
- `docker build` step `pip install -r requirements.txt` fails.
- `ERROR: Cannot install fastapi==0.115.0 and pydantic==1.9.0 because these package versions have conflicting dependencies.`
- `ERROR: ResolutionImpossible`; npm: `ERESOLVE unable to resolve dependency tree`.

## Where to look
- `jenkins_console` build stage; `git_recent_commits` / `git_show` for requirements.txt or package.json changes.

## Confirm
- The commit just before the failure changed a version pin named in the error.

## Fix
- Align the pins (e.g. pydantic>=2 for recent FastAPI), rebuild; use a lock file.

## Prevention
- Dependabot/renovate PRs with CI; build the image in PR checks, not only on deploy.
