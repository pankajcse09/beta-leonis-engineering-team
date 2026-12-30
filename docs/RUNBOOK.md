# Runbook

Run everything from the repo root unless stated otherwise. All settings are in
the [README](../README.md#configuration), as is
[troubleshooting](../README.md#troubleshooting).

## Set up

Needs Python 3.12, uv, Node.js, and the Claude Code CLI logged in with a Claude
subscription.

```bash
uv sync
(cd apps/dashboard && npm install)
cp .env.example .env    # never commit .env
```

See [KNOWN-GAPS](KNOWN-GAPS.md) for the `.env.example` entries that have no effect.

## Run

```bash
# Terminal 1: API on http://127.0.0.1:8000
uv run uvicorn beta_leonis.api.main:app --app-dir src --host 127.0.0.1 --port 8000

# Terminal 2: dashboard on http://localhost:5173
cd apps/dashboard && npm run dev
```

Check the API: `curl http://127.0.0.1:8000/health`

## Test

```bash
# Backend: all tests (about 2.5 minutes)
uv run python -m unittest discover -s tests -t .

# Backend: one module
uv run python -m unittest tests.unit.test_routing

# Dashboard
cd apps/dashboard
npm run lint
npm run build    # includes the type check
npm test
```

Backend tests use temporary databases and `tests/fixtures/fake_claude.py`, so
they never call Claude. Dashboard tests stub `fetch`.

## Back up

Use the [backup commands in the README](../README.md#data-and-migrations) before
upgrading. Schema migrations run automatically when the API starts.
