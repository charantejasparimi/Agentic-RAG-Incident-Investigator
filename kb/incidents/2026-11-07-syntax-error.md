# Incident 2026-11-07: API down right after a green build
- service: backend
- category: app.syntax_error
- signature: `SyntaxError: invalid syntax` in a module not covered by tests
- cause: unfinished edit merged; tests did not import the module.
- fix: rolled back to the previous tag, then fixed; added compileall to CI.
