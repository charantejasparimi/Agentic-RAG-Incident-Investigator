# Jenkins test stage failure

## Symptoms
- Pipeline fails in the Test stage; console ends with `==== 1 failed, 41 passed in 6.1s ====`.
- `FAILED tests/test_orders.py::test_total - AssertionError: assert 90 == 100`.

## Where to look
- `jenkins_console` (pytest summary at the end), `git_recent_commits` for the change to the tested code.

## Confirm
- The failing test exercises code changed in the latest commits. Flaky tests fail intermittently on unrelated commits.

## Fix
- Fix the code or update the test if behaviour changed on purpose; re-run the pipeline.

## Prevention
- Run tests on PRs before merge to the deploy branch.
