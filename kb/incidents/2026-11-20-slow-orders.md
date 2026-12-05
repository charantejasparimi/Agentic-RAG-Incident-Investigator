# Incident 2026-11-20: p95 latency alert on /orders
- service: orders-api
- category: perf.latency_regression
- signature: `slow request GET /orders took 2400ms`
- cause: a new enrichment call made one HTTP request per order (N+1).
- fix: batched the enrichment call; p95 back to 120 ms.
