# Known gaps

Mismatches and unfinished parts found in the code. Limits of the design are in
the [README](../README.md#known-limitations). Remove an entry once it is fixed.

Last checked: 2026-12-30.

## Configuration

- `.env.example` sets `LLM_PROVIDER=openai` and has `OPENAI_*` entries, but
  `integrations/llm.py` only supports Anthropic. With that file copied,
  `/api/v1/system/status` and chat replies name the provider as `openai`.
- `.env.example` sets `BETA_LEONIS_LOG_LEVEL`, which is ignored. The setting is
  read from `LOG_LEVEL`.
- The `openai` package is a dependency, but nothing in `src/` or `tests/`
  imports it.

## Code

- The `beta-leonis` command only prints a greeting. `python -m beta_leonis`
  starts the API.
- `voice/` and `observability/` are empty packages.
- The module description in `orchestration/workflow_policy.py` says a HIGH
  review risk always pauses the chain. Since root-cause routing was added, HIGH
  goes back for rework when a HIGH finding names the cause.

## README

- The install and run commands use the old folder `~/Developer/jarvis-factory`.
- "Data and migrations" stops at schema version 4. The code is at version 5.
- The table in "Using the dashboard" leaves out the Orchestrator page.

## Process

- There is no CI. Tests only run when someone runs them.
