# Architecture

The [README](../README.md#architecture) has the overview diagram and the plan
lifecycle. This page maps them to the code.

## Parts

| Part | Where | Role |
| --- | --- | --- |
| API | `src/beta_leonis/api/` | FastAPI routes. `main.py` builds every service at startup and holds them on `app.state` |
| Agents | `src/beta_leonis/agents/` | Agent registry, CLI policies, workspaces, task execution, automatic chain |
| Orchestration | `src/beta_leonis/orchestration/` | Planning, approval gates, routing, security gate, business workflow |
| Integrations | `src/beta_leonis/integrations/` | `claude_cli.py` (interactive, PTY), `claude_headless.py` (`claude -p`, no tools), `llm.py` (Anthropic API) |
| Storage | `src/beta_leonis/memory/` | SQLite stores |
| Settings | `src/beta_leonis/config/` | `settings.py`, and `legacy_layout.py` for the move from the JARVIS name |
| Dashboard | `apps/dashboard/src/` | React pages. `api.ts` is the API client |

## Data flow

1. The dashboard calls the REST API and polls it for changes. Terminal bytes go
   over a WebSocket.
2. Services change state through `TaskQueueStore` or `BusinessStore`.
3. Claude Code runs in a workspace folder. A planning session writes `plan.json`.
   An agent receives `TASK.md` and answers in `RESULT.md`. Business planning calls
   use no tools and return JSON.
4. In gated plans, the backend checks the project and the result, then records the
   next state. In manual plans, you record the outcome.

Rules are enforced in the backend. The dashboard only shows what it allows.

## Storage

| Database (default) | Contents |
| --- | --- |
| `data/beta-leonis-tasks.db` | Plans, tasks, events, executions, business plans, requirements. The source of truth |
| `data/beta-leonis-workflows.db` | LangGraph checkpoints for the plan approval gate |
| `data/beta-leonis.db` | Chat sessions and messages |

- The task database schema is at version 5 (`PRAGMA user_version`). Migrations
  are the `_migrate_vN` methods in `memory/task_queue.py`. Version 5 adds
  `requirements_baselines`, the versions of the approved requirements.
- Migrations only add tables and nullable columns. The one exception is version
  4, which rewrites stored file paths.
- The security gate keeps its baselines next to the task database, where the
  agents' file tools are denied.
- The default paths are relative, so start the API from the repo root.

## Two things called "orchestrator"

- `app.state.orchestrator`: the LangGraph graph that pauses a plan for approval
  (`orchestration/graph.py`).
- `app.state.team_orchestrator`: the coordinator of the six agents
  (`orchestration/orchestrator.py`), shown on the Orchestrator page.
