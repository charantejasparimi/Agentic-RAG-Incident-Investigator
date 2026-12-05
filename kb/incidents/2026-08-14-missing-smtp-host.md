# Incident 2026-08-14: notifications service crashed after deploy
- service: notifications-api
- category: config.missing_env
- signature: `KeyError: 'SMTP_HOST'`
- cause: a new email setting was added in code but not to the server .env.
- fix: added SMTP_HOST to .env, redeployed. Added the variable to .env.example.
