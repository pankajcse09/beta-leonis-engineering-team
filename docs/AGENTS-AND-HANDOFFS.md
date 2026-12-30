# Agents and handoffs

These are the product agents that Beta Leonis runs. The Claude Code helpers used
to develop this repo are in `.claude/agents/`.

## Agents

| Agent ID | Started by | Permission mode |
| --- | --- | --- |
| `product_manager` | You; by the business workflow in business plans | manual; no tools in business plans |
| `solution_architect` | Automatic chain | manual |
| `developer` | Automatic chain | manual |
| `code_reviewer` | Automatic chain | plan (read-only) |
| `qa_engineer` | Automatic chain | manual |
| `devops_engineer` | You | manual |

"Started by" describes gated plans. In manual plans you start every task.
DevOps tasks need an acknowledgement in the Execution Queue. Starting one from the
Orchestrator page counts as the acknowledgement.

- Definitions: `agents/registry.py`
- Permissions, prompts and the `TASK.md` text: `agents/cli_policies.py`
- Who runs automatically: `AUTO_AGENTS` in `orchestration/workflow_policy.py`

## How work is handed over

Agents never talk to each other. Each one writes `RESULT.md` in its own
`.beta-leonis/tasks/<task_id>/` folder. The backend reads it, runs the security
gate, and writes the next agent's `TASK.md`, which also points to the results of
the tasks it depends on. In business plans, the backend writes the Product
Manager's `RESULT.md` itself.

## Marker lines in RESULT.md

| Line | Written by | Meaning |
| --- | --- | --- |
| `BETA-LEONIS-STATUS: COMPLETE` or `BLOCKED: <reason>` | Every agent | The last matching line counts |
| `BETA-LEONIS-RISK: <level>` | Code Reviewer | The highest level counts |
| `BETA-LEONIS-FINDING: <cause> <level>: <text>` | Code Reviewer, QA | One line per problem |
| `BETA-LEONIS-OWASP: <A01-A10> PASS, FAIL or N/A` | Code Reviewer | All ten categories are required |
| `BETA-LEONIS-CHANGE-REQUEST: <text>` | An agent that needs different requirements | Holds the work for your decision |

The parsers are in `workflow_policy.py`, `routing.py` and
`requirements_approval.py`. If you change a marker, change its parser, the
instructions in `cli_policies.py`, the resume prompt in
`interactive_execution.py` and the tests together.

## Where a finding goes

| Cause | Fixed by |
| --- | --- |
| `DESIGN` | Solution Architect |
| `CODE`, `SECURITY` | Software Developer |
| `TEST` | QA Engineer |

`LOW` does not hold the work. `MEDIUM` and `HIGH` go back automatically. If the
responsible task has not run yet, it gets the finding as a note instead.
`CRITICAL`, and anything the router cannot place, waits for you.
See [Automatic chain and Orchestrator](features/orchestrator.md).
