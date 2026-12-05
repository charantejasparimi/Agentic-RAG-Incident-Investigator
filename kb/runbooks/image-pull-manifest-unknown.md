# Image pull failed: manifest unknown / access denied

## Symptoms
- Deploy: `Error response from daemon: manifest for registry/orders-api:1234 not found: manifest unknown`.
- `pull access denied for orders-api, repository does not exist or may require 'docker login'`.

## Where to look
- `jenkins_console`: did the push stage run and succeed for that tag? Is IMAGE_TAG the same in build and deploy?
- Registry login lines (`Login Succeeded`) before the pull.

## Confirm
- The tag in the pull error was never pushed (push stage skipped/failed) or the tag variable was empty/wrong.

## Fix
- Re-run the pipeline so the tag is pushed, or deploy an existing tag; fix the IMAGE_TAG wiring.

## Prevention
- Fail the deploy stage early if `docker manifest inspect` fails; never fall back silently to `latest`.
