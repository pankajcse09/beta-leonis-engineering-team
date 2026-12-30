# Beta Leonis Agentic Software Engineering Expert Team

Beta Leonis is a local, human-supervised software engineering factory. You describe a
project in the dashboard, Claude Code drafts a task plan, you approve it, and six
specialist agents carry out the tasks one at a time in interactive Claude Code
sessions that you watch and control from the browser.

Every plan needs a human approval. New plans then use a **gated workflow**:
you run the Product Manager's tasks and approve the requirements, after which
the Architect, Developer, Code Reviewer and QA tasks run automatically one at
a time. DevOps tasks always stay manual. Plans created before this workflow
existed keep the fully manual flow, where every task is dispatched and
completed by hand.

> **Not a sandbox.** Claude Code runs as your macOS user inside the task
> workspace. Beta Leonis restricts what it is told and which tools it may use, but you
> must still review every permission prompt Claude Code shows.

---

## Contents

- [Features](#features)
- [Architecture](#architecture)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Running](#running)
- [Using the dashboard](#using-the-dashboard)
- [Business-first workflow](#business-first-workflow)
- [Agents](#agents)
- [Security model](#security-model)
- [API reference](#api-reference)
- [Data and migrations](#data-and-migrations)
- [Testing](#testing)
- [Project layout](#project-layout)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)
- [License](#license)

---

## Features

- **Plan Builder:** describe a project (objective, stack, language, framework,
  database, architecture, testing, deployment and constraints). Claude Code
  generates `plan.json` in an isolated planning workspace.
- **In-browser Claude Code terminal:** a real pseudo-terminal streamed over a
  WebSocket to xterm.js, with resize and stop. A manual handoff command is
  provided if you prefer your own terminal.
- **Validated import:** the plan is checked before anything is saved. Invalid
  plans are kept on disk with the errors shown so they can be fixed and
  re-validated.
- **Plans:** history and details for every plan: objective, project details,
  risk profile, task list and execution history.
- **Approval Center:** per-risk and per-agent summary, confirmation dialogs, an
  optional approval comment and a required rejection reason. Duplicate
  decisions are refused.
- **Execution Queue:** eligibility checks, one task at a time, explicit
  acknowledgement for high-risk, critical and DevOps tasks, stop, resume, retry
  within the attempt limit, and a deliberate completion step.
- **Tasks:** filter by status (All, Awaiting approval, Queued, Blocked, Running,
  Completed, Failed, Cancelled), agent, risk, plan and dependencies; group the
  results; see in words why a task is blocked.
- **Live Activity:** a stream of orchestration events, filterable by type. No
  secrets or terminal output are stored in events.
- **Light and dark themes:** switch between Light, Dark and System (follows
  your OS setting) from the top bar. The choice is saved in the browser and
  also applies to the Claude Code terminal.

## Architecture

```
 Browser (React + Vite, apps/dashboard)
   │  REST (fetch)                 │  WebSocket (terminal bytes)
   ▼                               ▼
 FastAPI (127.0.0.1:8000, src/beta_leonis/api)
   ├─ PlanningService ──────┐
   ├─ InteractiveExecution ─┼─► TerminalSessionManager ─► PTY ─► claude (CLI)
   ├─ LangGraph approval gate (SQLite checkpoint)
   └─ TaskQueue (SQLite, source of truth)
         plans · tasks · task_events · planning_sessions · task_executions

 workspaces/
   planning-<planning_id>/   CLAUDE_TASK.md, plan.json
   project-<plan_id>/        project code (own local git repo)
     .beta-leonis/tasks/<task_id>/TASK.md, RESULT.md
```

**Lifecycle**

1. **Prepare.** `POST /plans/prepare` creates `workspaces/planning-<id>/` with
   `CLAUDE_TASK.md` and records a draft plan.
2. **Plan.** Start a Claude Code session from the Plan Builder, or run the
   manual command. Claude writes `plan.json` and nothing else.
3. **Import.** Beta Leonis validates the plan, prefixes task IDs with the first 8
   characters of the planning ID (for example `5a5286d7-impl`) so they never
   collide across plans, saves the tasks and pauses at the LangGraph approval
   gate.
4. **Approve or reject** in the Approval Center. Approval queues tasks; it does
   not run anything.
5. **Execute** in the Execution Queue: *Prepare* writes `TASK.md` with the
   agent's instructions, and *Start Claude Code* opens the session.
6. **Review.** When Claude Code exits, the task waits in *awaiting review*. You
   then choose one of:
   - **Submit completion** with a summary. Dependent tasks unlock.
   - **Mark failed.** You can retry the task up to the attempt limit (3).
   - **Cancel.** The task returns to the queue.
   - **Resume.** Claude Code relaunches with `--continue`.

Statuses shown in the Plan Builder: Preparing, Waiting for Claude Code,
Planning in progress, Plan ready, Importing, Imported, Failed.

### Gated workflow (new plans)

Plans imported from now on (`DEFAULT_WORKFLOW_MODE=gated_auto`) follow this
flow:

| Step | Agents | Who acts |
| --- | --- | --- |
| 1. Plan approval | — | You, in the Approval Center |
| 2. Requirements | Product Manager | You prepare, start and submit (manual) |
| 3. Requirements approval | — | You approve, or request changes |
| 4. Automatic chain | Solution Architect → Software Developer → Code Reviewer → QA Engineer | Beta Leonis starts and completes each task |
| 5. Delivery | DevOps Engineer | You (manual, with acknowledgement) |

- **Requirements gate.** Until you approve the requirements, every other task
  shows *"Waiting for requirements approval"* and cannot be started.
  **Request changes** reopens the Product Manager tasks with your feedback in
  their `TASK.md` and holds the dependent tasks again.
- **Automatic chain.** Beta Leonis starts the next ready chain task whenever no
  Claude Code task session is running. Each agent finishes by writing
  `RESULT.md` with a final line `BETA-LEONIS-STATUS: COMPLETE` (or
  `BETA-LEONIS-STATUS: BLOCKED: <reason>`). When that line is present and the
  terminal has been quiet for `AUTO_COMPLETE_IDLE_SECONDS`, Beta Leonis ends the
  session, submits `RESULT.md` as the result summary, and unlocks the next
  tasks. If several tasks are ready, they run in agent order.
- **You still answer Claude Code's permission prompts** (file edits, shell
  commands) in the terminal. A session waiting on a prompt is never ended by
  Beta Leonis.
- **The chain pauses** if a task reports BLOCKED, exits without the COMPLETE
  line, fails to start, or you stop its session. The task is left for you to
  review in the Execution Queue (submit, fail and retry, or cancel). Then
  click **Resume** on the chain banner. You can also **Pause** the chain at any
  time; a running task is allowed to finish.
- **COMPLETE is not enough.** The Orchestrator checks every result before the
  next agent starts. See [Orchestrator](#orchestrator).
- High-risk tasks inside the chain are acknowledged by your requirements
  approval. DevOps tasks are never started automatically.
- Set `DEFAULT_WORKFLOW_MODE=manual` to import new plans with the fully manual
  flow.

## Orchestrator

The **Orchestrator** page coordinates all six agents of a gated plan. It is
ordinary code, not another AI model, so the same result always gets the same
decision.

- **Hub and spoke.** Agents report only to the Orchestrator, in their own
  `RESULT.md`. It passes on what each agent needs in that agent's `TASK.md`.
- **Root-cause routing.** The Code Reviewer and QA write one line per problem:
  `BETA-LEONIS-FINDING: <cause> <level>: <text>`.

| Cause | Goes to |
| --- | --- |
| `DESIGN` | Solution Architect |
| `CODE`, `SECURITY` | Software Developer |
| `TEST` | QA Engineer |

  `MEDIUM` and `HIGH` findings go back automatically, and every task that builds
  on the changed work runs again. With several causes, the earliest agent goes
  first and each agent gets its own points. `LOW` findings do not hold the work.
- **Your approval covers one version.** When you approve the requirements, their
  exact content is stored in the task database as a numbered version. Before a
  task starts and after it ends, the project is compared with it. Any difference
  withdraws the approval and holds every engineering task, also in the Execution
  Queue. An agent can also ask for a change with
  `BETA-LEONIS-CHANGE-REQUEST: <text>`. The Orchestrator page shows what would
  change:
  - **Approve new version** binds the approval to it, and all engineering work
    done so far runs again. A request in words is added to
    `.beta-leonis/approved/CHANGES.md`.
  - **Reject and restore** puts the approved files back and sends the agent back
    to work with your comment.

  It covers `.beta-leonis/approved/` and, for Plan Builder projects,
  `docs/requirements/` and the Product Manager's `RESULT.md`.
- **Security gate.** After every task, code checks the project for secrets,
  OWASP code patterns, changes by the read-only
  reviewer, delivery files changed by anyone but DevOps, writing into another
  agent's reports, links out of the project, and mass deletion. The Code
  Reviewer must also report all ten OWASP Top 10:2025 categories.
- **You decide** when a finding is `CRITICAL`, the gate finds a secret or a scope
  violation, a report is incomplete or unclear, the same security problem is
  still there after rework, or a task was already sent back 3 times. You also
  approve the plan and the requirements, and start the Product Manager and
  DevOps. **Accept result** needs a confirmation when something is open;
  **Send back** needs a comment. Every decision is in the activity log.

`GET /api/v1/orchestrator` returns the next step of every plan, and
`POST /api/v1/orchestrator/plans/{plan_id}/decisions` records a decision.

## Requirements

| Tool | Version used |
| --- | --- |
| macOS or Linux (PTY support required) | macOS 27 |
| Python | 3.12 (see `.python-version`) |
| [uv](https://docs.astral.sh/uv/) | any recent |
| Node.js / npm | Node 26 |
| Claude Code CLI | 2.1.x, logged in with a Claude subscription |

Check Claude Code is installed and signed in with your subscription:

```bash
claude --version
claude auth status
```

Beta Leonis uses your existing Claude Code login. It does **not** need an Anthropic
API key to run tasks, and it never reads or copies your Claude credentials.

## Installation

```bash
cd ~/Developer/jarvis-factory

# Backend dependencies
uv sync

# Dashboard dependencies
cd apps/dashboard && npm install && cd ../..

# Local configuration
cp .env.example .env    # then edit as needed; never commit .env

# Git hooks: block commits on main and pushes to it (see docs/RUNBOOK.md)
install -m 755 .githooks/* "$(git rev-parse --git-common-dir)/hooks/"
```

## Configuration

Settings are read from environment variables or `.env` (case-insensitive).

| Variable | Default | Purpose |
| --- | --- | --- |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | API bind address. Keep it on loopback. |
| `DATABASE_PATH` | `data/beta-leonis.db` | Chat and session memory |
| `WORKFLOW_CHECKPOINT_PATH` | `data/beta-leonis-workflows.db` | LangGraph checkpoints |
| `TASK_QUEUE_DATABASE_PATH` | `data/beta-leonis-tasks.db` | Plans, tasks, events, executions |
| `WORKSPACE_ROOT` | `<project>/workspaces` | Planning and project workspaces |
| `CLAUDE_EXECUTABLE` | `claude` resolved from `PATH` | Absolute path to the Claude Code CLI |
| `MAX_PLANNING_SESSIONS` | `1` | Concurrent planning sessions |
| `MAX_EXECUTION_SESSIONS` | `1` | Concurrent task sessions |
| `DASHBOARD_ORIGINS` | `["http://localhost:5173","http://127.0.0.1:5173"]` | Browser origins allowed to change state and open terminals (JSON list) |
| `LEGACY_SDK_EXECUTION_ENABLED` | `false` | Re-enables the old non-interactive SDK execution endpoint. Leave it off. |
| `DEFAULT_WORKFLOW_MODE` | `gated_auto` | Workflow for newly imported plans: `gated_auto` or `manual` |
| `AUTO_COMPLETE_IDLE_SECONDS` | `20` | Quiet time after `BETA-LEONIS-STATUS: COMPLETE` before Beta Leonis ends an automatic session |
| `AUTO_CHAIN_POLL_SECONDS` | `3` | How often the automatic chain checks for work |
| `HEADLESS_MAX_CONCURRENCY` | `2` | Concurrent business planning / requirements calls to Claude Code |
| `BUSINESS_TURN_TIMEOUT_SECONDS` | `300` | Time limit for one business planning reply |
| `REQUIREMENTS_TIMEOUT_SECONDS` | `900` | Time limit for generating or revising requirements |
| `ANTHROPIC_API_KEY` | empty | Used **only** by the `/api/v1/chat` endpoint. It is removed from the environment of every Claude Code process. |

Dashboard (`apps/dashboard`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Backend URL; the WebSocket URL is derived from it |

## Running

Run the backend and the dashboard in separate terminals:

```bash
# Terminal 1: API
cd ~/Developer/jarvis-factory
uv run uvicorn beta_leonis.api.main:app --app-dir src --host 127.0.0.1 --port 8000

# Terminal 2: dashboard
cd ~/Developer/jarvis-factory/apps/dashboard
npm run dev
```

Open <http://localhost:5173>. The sidebar shows whether the API is connected
and which Claude Code account and CLI version are in use.

Health checks:

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/api/v1/claude/status
```

## Using the dashboard

| Page | What it is for |
| --- | --- |
| **Overview** | Agent and task counts, plans awaiting approval, queued or blocked tasks, recent activity |
| **Agent Workflow** | Animated map of a plan: every agent, its state, and each hand-off as it happens. Replay a past run or play a demo |
| **Business Planning** | Describe a business need in plain language, refine the business plan with Beta Leonis, approve it (gate 1) |
| **Requirements Review** | Review the Product Manager's SRS, requirements, stories and traceability; approve them (gate 2) |
| **Plan Builder** | Create a plan, run Claude Code, preview and import `plan.json` |
| **Plans** | Plan history and details |
| **Approval Center** | Approve (optional comment) or reject (reason required) imported plans |
| **Agents** | Six specialist agents, their status and permission mode |
| **Execution Queue** | Prepare, start, review, complete, fail, cancel and retry tasks |
| **Tasks** | Filter, group and search all tasks |
| **Live Activity** | Event stream with a type filter |

**Theme.** Use the Light / Dark / System switch in the top bar. Colours are
CSS custom properties defined in `apps/dashboard/src/theme.css` (one set per
theme); the stylesheets reference them with `var(--c-…)`.

### Watching the agents work

**Agent Workflow** draws the selected plan from its real tasks and dependencies.

- **Orchestrator rail.** The bar above the agents says what the Orchestrator is
  doing. An orange light going down starts an agent, a blue light going up is its
  report, and a yellow light going down sends work back to be fixed. The grey
  wires between agents show the order of the work, not messages between them.
- **Shields** are the security gate: blue while checking, green when passed, red
  when stopped. A yellow **Round 2** label means the task was sent back once.
- **Live** follows the plan: new events are read every 1.5 seconds. Blue tools
  under an agent are the ones it is using.
- **Replay** plays back the plan's recorded events (the first 500) with a
  timeline and speed control. Nothing is run again.
- **Demo** plays a made-up run. It never contacts the API.
- Click a tile for its inputs, outputs, dependencies and the page where you act
  on it. Drag to move, pinch or Ctrl/Cmd + scroll to zoom, **Follow** to keep
  the working agent in view.

| State | Meaning |
| --- | --- |
| Idle | Waiting for earlier work or an approval |
| Ready | Queued; can be started |
| Running | A Claude Code session is working on it |
| Being checked | The session ended; the security gate and the Orchestrator are looking at the result |
| Needs you | An approval is due, or a session ended (or was lost) and needs review |
| Completed | Finished |
| Error | Failed, reported BLOCKED, or stopped by the security gate or a critical finding |

With *reduce motion* switched on in your operating system, states still change
but the travelling lights and camera moves are off.

### Creating a plan

1. Go to **Plan Builder**, fill in the objective (required) and any project
   details, and click **Create Plan**.
2. Click **Start Claude Code session**. The first time, Claude Code asks whether
   you trust the workspace folder; answer in the browser terminal.
3. Let Claude write `plan.json`, approving file writes when asked. Then stop
   the session or type `/exit`.
4. Check the preview. If validation fails, fix `plan.json` (or ask Claude to)
   and click **Re-validate**.
5. Click **Import Plan**.

**Manual handoff.** Expand *Manual handoff* to copy the exact command and run
it in your own terminal from the planning workspace, then return to import.

### Approving and executing

For gated plans, see [Gated workflow](#gated-workflow-new-plans). In short:
approve the plan, run the Product Manager tasks below, approve the
requirements under **Requirements awaiting approval** in the Approval Center,
then watch the chain banner in the Execution Queue. Run the DevOps tasks
yourself at the end.

For manual plans:

1. In **Approval Center**, open the plan, review the risk and agent summary,
   and approve or reject it.
2. In **Execution Queue**, select a ready task:
   - **Prepare Execution.** For high-risk, critical or DevOps tasks you must
     tick the acknowledgement first.
   - **Start Claude Code.** Answer permission prompts in the terminal. Claude
     writes `.beta-leonis/tasks/<task_id>/RESULT.md` in the project workspace.
   - When the session ends, review `RESULT.md` and the changed files, then
     choose **Submit completion** (summary required), **Mark failed**,
     **Cancel** or **Resume Claude Code**.

## Business-first workflow

Start in **Business Planning** when you have a business need rather than a
technical specification. No programming language, framework, database or
architecture is asked for: the specialist agents decide those after your two
approvals.

| Stage (shown from the backend) | What happens | Who acts |
| --- | --- | --- |
| Business intake | You describe the need. Beta Leonis asks business questions only when they matter. | You |
| Refinement in progress | Beta Leonis drafts business plan versions. Each version records *what changed*. | You and Beta Leonis |
| Awaiting business plan approval | **Gate 1.** Approve a specific version, or request further changes. | You |
| Product Manager working | Beta Leonis creates the engineering plan and the Product Manager writes the SRS. | Product Manager |
| Requirements ready / awaiting approval | **Gate 2.** Review in the Requirements Review Center; send feedback, request changes or approve. | You |
| Solution Architect ready → autonomous engineering active | The existing automatic chain runs: Architect → Developer → Code Reviewer → QA. | Beta Leonis |
| — | DevOps stays manual. | You |

**Business Planning.** A conversation on the left and the latest plan on the
right: business context, scope (in/out), workflows, rules, constraints,
capability groups and deliverables, assumptions (confirmed / to confirm), open
questions, risks, dependencies and MoSCoW priorities. You can:

- answer questions or type changes (quick actions: *Add requirement*, *Remove
  requirement*, *Edit scope*, *Change priorities*, *Clarify assumption*);
- stage structured edits on the plan itself (remove an item, move it to
  another priority, confirm an assumption) and click **Regenerate refined
  plan**;
- choose **Generate plan now** if Beta Leonis keeps asking questions;
- open any earlier version (read-only) and its *what changed* list;
- **Request Further Changes** or **Approve Business Plan**. The approval
  dialog summarises objective, scope, capabilities, deliverables, assumptions,
  risks, priorities and outstanding questions. Only the latest version can be
  approved; the version number is sent and checked by the backend.

**Requirements Review Center.** Tabs for the SRS, functional requirements
(ID, title, description, rationale, priority, stakeholders, acceptance
criteria, dependencies, confirmed / assumption), non-functional requirements
(no invented targets: unknown measures show *To be confirmed*), user stories
(*As a…, I want…, so that…* with acceptance criteria), workflows (main,
alternative, exception), the traceability matrix (objective → capability →
requirement → story → criteria), assumptions and open questions, and version
history with decisions. The summary shows counts, unresolved questions,
unconfirmed assumptions, coverage and validation results. Approval is blocked
while the latest version has validation errors (for example a story that
references an unknown requirement).

- Feedback that would change the approved business scope is not applied to
  the requirements. The page shows it as a scope change: **Revise business
  plan** reopens the business plan for refinement and re-approval (the
  requirements are then regenerated), **Discard request** drops it.
- **Approve Requirements** completes the Product Manager task, writes the
  approved package, and the Solution Architect starts automatically.

**Where things are stored.** All state is in the task-queue database (see
[Data and migrations](#data-and-migrations)); every version and decision is
kept. After the business plan is approved, files are written to the plan's
project workspace (`workspaces/project-<plan_id>/`, the same folder the agents
work in):

| Path | Contents |
| --- | --- |
| `.beta-leonis/business-plan/vN/` | Each approved business plan version (`business_plan.json`, `BUSINESS_PLAN.md`) |
| `.beta-leonis/requirements/vN/` | Each requirements version (`requirements.json`, `SRS.md`) |
| `.beta-leonis/approved/` | The approved package: `BUSINESS_PLAN.md`, `business_plan.json`, `SRS.md`, `requirements.json` |

Every later agent's `TASK.md` has an *Approved inputs (authoritative)* section
that points to `.beta-leonis/approved/` and says that assumptions and open
questions are not confirmed.

**How Beta Leonis calls Claude Code here.** Business planning and requirements
writing use Claude Code's print mode (`claude -p`) with your existing Claude
login: no API key, all tools disabled (`--tools ""`), no MCP servers, no
session files, prompt on stdin. These calls cannot read or change files or run
commands, so they have no permission prompts. Output that is not valid JSON
for the expected shape gets one automatic correction attempt; after that the
page shows an error with **Retry**. A job interrupted by a Beta Leonis restart is
marked failed and can be retried. The Product Manager task in this workflow is
managed by the Requirements Review Center: the Execution Queue shows a note
instead of controls.

## Agents

| Agent | Responsibility | Claude Code permission mode |
| --- | --- | --- |
| Product Manager | Requirements, user stories, acceptance criteria | manual |
| Solution Architect | Architecture, data model, API contracts | manual |
| Software Developer | Implementation | manual |
| Code Reviewer | Review and findings; does not edit code | plan (read-only) |
| QA Engineer | Test strategy and automated tests | manual |
| DevOps Engineer | Build, containers, CI configuration (sensitive) | manual, needs acknowledgement |

In gated plans, the Solution Architect, Software Developer, Code Reviewer and
QA Engineer tasks are dispatched automatically; the Product Manager and DevOps
Engineer tasks are always run by you. The Code Reviewer runs in plan
(read-only) mode, so you approve leaving plan mode before it writes
`RESULT.md`. Each agent card shows its own progress bar.

Each agent receives its own responsibilities, deliverables and restrictions in
`TASK.md` and through `--append-system-prompt`. Policies live in
`src/beta_leonis/agents/cli_policies.py`.

## Security model

**Network**
- The API binds to `127.0.0.1`. Host headers other than loopback are rejected.
- `POST`, `PUT`, `PATCH` and `DELETE` requests from origins outside
  `DASHBOARD_ORIGINS` get 403.
- Terminal WebSockets require an allowed `Origin` and a loopback client.

**Processes**
- Only the configured Claude Code executable can be launched. It is started
  with an explicit argument list, never through a shell.
- There is no endpoint that runs arbitrary shell commands.
- Business planning and requirements calls run Claude Code in print mode with
  every tool disabled, no MCP servers and project/local settings only; the
  prompt is passed on stdin, never as a shell string.
- The child environment is an allowlist (HOME, USER, PATH, LANG, TMPDIR, TZ,
  LC_*, terminal variables). All `ANTHROPIC_*` and `CLAUDE_*` variables are
  removed, so an API key or custom endpoint in `.env` can't switch Claude Code
  away from your subscription login.
- `--setting-sources project,local` and `--strict-mcp-config` keep your
  global Claude settings and MCP servers out of these sessions. Beta Leonis never
  modifies your global Claude configuration.
- Bypass-permissions mode is disabled and Claude Code permission prompts are
  preserved.

**Deny rules applied to every session**
- External side effects: `git push`, `gh`, `docker push` and `docker login`,
  `kubectl`, `helm`, `terraform apply` and `destroy`, `aws`, `gcloud`, `az`,
  `vercel`, `flyctl`, `heroku`, `npm publish`, `twine`, `mvn deploy`,
  `gradle publish`, `ssh`, `scp`.
- Secrets: reading the Beta Leonis `.env` files, the `data/` folder, `~/.ssh`,
  `~/.aws` and Claude credential files.
- Beta Leonis itself: editing its own `src/`, `apps/` and `data/` folders.
- Planning sessions additionally deny Bash, WebFetch and NotebookEdit.

**Data**
- Planning and task IDs are validated on the server.
- Workspace paths are resolved through `WorkspaceManager`, which rejects
  traversal and symlink escapes.
- Persistent events never contain terminal output, environment values or
  credentials. Terminal scrollback (512 KB) lives only in memory.

**Human control**
- Plans are never approved or rejected automatically, and approval never
  starts execution.
- A task is never completed because a process exited or files appeared.
- Nothing is pushed or deployed by Beta Leonis.

## API reference

Interactive docs: <http://127.0.0.1:8000/docs>.

**Orchestration**

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/orchestration/plans/prepare` | Create a planning workspace and draft plan |
| POST | `/api/v1/orchestration/plans` | Create a plan (existing endpoint) |
| GET | `/api/v1/orchestration/plans` | List plans with task, risk and agent counts |
| GET | `/api/v1/orchestration/plans/{plan_id}` | Plan details, tasks, workflow and executions |
| POST | `/api/v1/orchestration/plans/import` | Validate and import `plan.json` |
| GET | `/api/v1/orchestration/planning/{planning_id}` | Planning status |
| GET | `/api/v1/orchestration/planning/{planning_id}/preview` | Validate `plan.json` without saving |
| POST | `/api/v1/orchestration/planning/{planning_id}/session` | Start a planning Claude Code session |
| GET | `/api/v1/orchestration/plans/{plan_id}/requirements` | Product Manager results and requirements state (gated plans) |
| POST | `/api/v1/orchestration/plans/{plan_id}/requirements/approve` | Approve requirements (optional `comment`); starts the automatic chain |
| POST | `/api/v1/orchestration/plans/{plan_id}/requirements/request-changes` | Reopen the Product Manager tasks (`reason` required) |
| DELETE | `/api/v1/orchestration/plans/{plan_id}` | Permanently delete a plan, its tasks, executions and events (409 while a task or Claude Code session is running; workspace files are kept) |
| POST | `/api/v1/orchestration/plans/{plan_id}/auto-chain/pause` | Pause the automatic chain |
| POST | `/api/v1/orchestration/plans/{plan_id}/auto-chain/resume` | Resume it (no task of the plan may be running) |
| GET | `/api/v1/orchestration/runs/{run_id}` | Workflow state |
| GET | `/api/v1/orchestration/runs/{run_id}/tasks` | Tasks for a run |
| GET | `/api/v1/orchestration/runs/{run_id}/events` | Events for a run |
| POST | `/api/v1/orchestration/runs/{run_id}/approve` | Approve a plan |
| POST | `/api/v1/orchestration/runs/{run_id}/reject` | Reject a plan |

**Execution**

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/execution/queue` | Tasks with eligibility and blocking reasons |
| GET | `/api/v1/tasks` and `/api/v1/tasks/{task_id}` | Tasks |
| GET | `/api/v1/tasks/{task_id}/execution` | Execution details and `RESULT.md` preview |
| GET | `/api/v1/tasks/{task_id}/executions` | Execution history |
| POST | `/api/v1/tasks/{task_id}/execution/prepare` | Write `TASK.md` (`acknowledge_sensitive` when required) |
| POST | `/api/v1/tasks/{task_id}/execution/start` | Launch or resume Claude Code |
| POST | `/api/v1/tasks/{task_id}/execution/submit` | Complete the task with a summary |
| POST | `/api/v1/tasks/{task_id}/execution/fail` | Mark the attempt failed |
| POST | `/api/v1/tasks/{task_id}/execution/cancel` | Stop and return the task to the queue |
| POST | `/api/v1/tasks/{task_id}/retry` | Re-queue a failed task within the attempt limit |
| POST | `/api/v1/tasks/{task_id}/execute` | Old SDK path; returns 403 unless `LEGACY_SDK_EXECUTION_ENABLED` is set |

**Claude Code and terminals**

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/claude/status` | CLI version and redacted login status |
| GET | `/api/v1/terminal/sessions` | Active and recent sessions |
| GET | `/api/v1/terminal/sessions/{session_id}` | Session details |
| POST | `/api/v1/terminal/sessions/{session_id}/stop` | Stop a session |
| WS | `/api/v1/terminal/sessions/{session_id}/stream` | Terminal stream (binary output; JSON `input` and `resize` messages) |

**Business planning and requirements** (`/api/v1/business`; IDs are 32-character hex)

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/plans` | Business plans with workflow stage |
| POST | `/plans` | Start business planning (`request` 10–8000 characters, optional `title`) |
| GET | `/plans/{id}` | Conversation, versions, decisions, requirements link, workflow |
| GET | `/plans/{id}/workflow` | Workflow stage and steps |
| GET | `/plans/{id}/versions/{version}` | One business plan version |
| POST | `/plans/{id}/messages` | Send a message (`message`, `edits`, `force_plan`); 202 |
| POST | `/plans/{id}/request-changes` | Record a change request (`comment`); 202 |
| POST | `/plans/{id}/approve` | Gate 1: approve `version` (must be the latest; optional `comment`) |
| POST | `/plans/{id}/retry` | Retry a failed business planning reply |
| GET | `/requirements` | Requirements specifications |
| GET | `/requirements/{id}?version=` | SRS, version, traceability, versions, decisions, workflow |
| POST | `/requirements/{id}/feedback` | Feedback for the Product Manager; 202 |
| POST | `/requirements/{id}/request-changes` | Record a change request and revise; 202 |
| POST | `/requirements/{id}/approve` | Gate 2: approve `version`; starts the Solution Architect |
| POST | `/requirements/{id}/retry` | Retry failed generation |
| POST | `/requirements/{id}/scope-change/accept` | Reopen the business plan for a scope change |
| POST | `/requirements/{id}/scope-change/dismiss` | Discard a proposed scope change |

Approvals are atomic: a second approval, an approval of an older version, an
approval while Beta Leonis is working, or a requirements approval with validation
errors gets 409. Requirements of business-workflow plans cannot be approved
through the older `/orchestration/plans/{plan_id}/requirements/approve`
endpoint.

**Other:** `/health`, `/api/v1/system/status`, `/api/v1/agents`,
`/api/v1/agents/monitor`, `/api/v1/events`, `/api/v1/chat`, `/api/v1/sessions`.

## Data and migrations

- All state is in SQLite under `data/` (WAL mode). The task queue is the
  source of truth; the dashboard holds no state of its own.
- Schema changes are additive and tracked with `PRAGMA user_version`. They run
  automatically on startup. Version 1 adds `plans.project_name` and the
  `planning_sessions` and `task_executions` tables. Version 2 adds the
  workflow columns on `plans` (`workflow_mode`, `requirements_status`,
  `requirements_comment`, `requirements_decided_at`, `auto_paused_reason`)
  and `task_executions.mode`. Existing plans keep `workflow_mode` empty and
  therefore stay manual. Version 3 adds the business workflow tables:
  `business_plans`, `business_plan_messages`, `business_plan_versions`,
  `business_plan_approvals`, `requirements_specs`, `requirements_versions` and
  `requirements_approvals`. Existing plans are not changed. Version 4
  rewrites the stored task file paths from `.jarvis/` to `.beta-leonis/`
  (audit records keep their original text).
- **Upgrading from the JARVIS name.** On startup Beta Leonis renames
  `data/jarvis*.db` to `data/beta-leonis*.db` (only when the default paths are
  in use and no new file exists) and each workspace's `.jarvis/` folder to
  `.beta-leonis/`. Nothing is deleted or overwritten. Result files that still
  end with `JARVIS-STATUS:` are accepted.
- Back up before upgrading:

  ```bash
  mkdir -p backups/$(date +%F)
  for db in beta-leonis beta-leonis-workflows beta-leonis-tasks; do
    sqlite3 data/$db.db ".backup backups/$(date +%F)/$db.db"
  done
  ```

- **Deleting a plan** (trash icon in **Plans**, or **Delete plan** on its
  detail page, confirmed by typing `DELETE`) removes it and everything recorded
  about it from the database, including its activity events and workflow
  checkpoint. It cannot be undone. Files in `workspaces/planning-<id>/` and
  `workspaces/project-<id>/` are kept; remove them yourself if you no longer
  need them.
- `data/`, `workspaces/`, `backups/` and `.env` are git-ignored.

## Testing

```bash
# Backend: unit and integration tests with a fake Claude CLI (no real Claude calls)
uv run python -m unittest discover -s tests -t .

# Dashboard
cd apps/dashboard
npx tsc -b
npm run lint
npm run build
npm test        # Vitest + Testing Library: business plan and requirements review/approval screens
```

The dashboard tests stub `fetch` inside each test; they never contact a
backend.

The backend tests run in a temporary directory with their own databases and
workspaces. They use `tests/fixtures/fake_claude.py` in place of the real CLI
and check that the planted API key never reaches the child process.

## Project layout

```
src/beta_leonis/
  api/            FastAPI app, routes and schemas
  agents/         registry, workspace manager, CLI policies, interactive execution
  integrations/   Claude Code CLI wrapper and PTY terminal sessions
  orchestration/  LangGraph workflow, planner and planning service
  memory/         SQLite task queue and conversation memory
  config/         settings
apps/dashboard/   React + Vite dashboard
tests/            unit and integration tests, fake Claude CLI
data/             SQLite databases (git-ignored)
workspaces/       planning and project workspaces (git-ignored)
```

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Dashboard shows "Unable to reach Beta Leonis" | Start the backend; check `VITE_API_BASE_URL`. |
| 403 "Origin not allowed" | Add the dashboard URL to `DASHBOARD_ORIGINS`. |
| Claude Code card says not logged in | Run `claude auth login` in your own terminal. |
| Session asks "Do you trust this folder?" | Expected the first time in each workspace; answer in the browser terminal. |
| "Maximum concurrent … sessions reached" | Only one planning and one execution session run at a time; stop the active one. |
| "Claude Code CLI was not found" | Install Claude Code or set `CLAUDE_EXECUTABLE` to its absolute path. |
| Import returns 409 | Stop the Claude Code session first, or the plan is already imported. |
| Prepare returns 428 | Tick the acknowledgement for high-risk, critical or DevOps tasks. |
| Task says "Waiting for requirements approval" | Gated plan: approve the requirements in the Approval Center first. |
| Chain banner shows **Paused** | Read the reason, resolve the task in the Execution Queue (submit, fail and retry, or cancel), then click **Resume**. |
| Automatic task keeps running after Claude finished | Claude did not end `RESULT.md` with `BETA-LEONIS-STATUS: COMPLETE`, or is waiting on a prompt. Answer it, or stop the session and review the task. |
| Vite refuses to start a second dev server | Stop the existing one, or pass `--bypass-lock` with a different `--port`. |

## Known limitations

- Claude Code is **not sandboxed**. It runs as your user; review prompts and
  changes carefully.
- Terminal scrollback is kept in memory only and is lost on backend restart.
  Resuming a task uses `claude --continue`.
- One planning session and one execution session run at a time, including
  automatic chain tasks.
- Automatic completion relies on the agent writing the
  `BETA-LEONIS-STATUS: COMPLETE` line honestly. Review the results of the
  automatic chain, at the latest before running the DevOps tasks.
- Root-cause routing relies on the Code Reviewer and QA naming the right cause.
  The security gate does not rely on any agent, but its OWASP rules are a small
  set of code patterns, not a full security scanner.
- The approval check sees changed files and explicit requests. It cannot see that
  an agent quietly built something else; the Code Reviewer has to report that.
- After an approved change, the Requirements Review page of a Business Planning
  project still shows the version from before it. The current documents are in
  `.beta-leonis/approved/`.
- The scope rules look at the project folder only. They do not see what an agent
  did elsewhere on your computer; Claude Code's permission prompts cover that.
- Results you submit in the Execution Queue are your own decision and skip the
  Orchestrator's confirmation step.
- In development, React StrictMode can log a harmless "WebSocket closed before
  the connection is established" warning.
- The dashboard bundle is about 630 KB, which triggers a Vite chunk-size
  warning.

## License

Released under the [MIT License](LICENSE).
