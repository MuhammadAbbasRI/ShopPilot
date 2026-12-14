# API list v0.4.0 (Ali, WBS task "API list", Week 1)

Demo data only. No real shop or customer data.

| File | What it is |
|---|---|
| `shoppilot_api.yaml` | Every request and answer (OpenAPI 3). Paste into editor.swagger.io to read it nicely |
| `endpoints.json` | The short list: method, path, who uses it, which week |
| `samples/` | One request and answer file per request, for the frontend, bot and PDF to build against |

The requests marked Week 2 (login, shop, categories, brands, products, stock, alerts, customers)
are live in `backend/`: on the test server at `/api/v1/...`, with docs at `/api/v1/docs`.
Bills, payments, khata and reports follow in Weeks 3 and 4.
