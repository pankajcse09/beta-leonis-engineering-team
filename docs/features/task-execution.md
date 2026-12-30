# Task execution

Runs one task in an interactive Claude Code session that you can watch and
control in the browser.

1. **Prepare** writes `TASK.md`. High-risk, critical and DevOps tasks need an
   acknowledgement first.
2. **Start** opens Claude Code in `workspaces/project-<plan_id>/`.
3. When the session ends, you submit, fail, cancel or resume the task. In a
   gated plan, the [automatic chain](orchestrator.md) handles its own tasks.

## Code

| What | Where |
| --- | --- |
| Attempt lifecycle | `agents/interactive_execution.py` |
| Permissions and `TASK.md` text | `agents/cli_policies.py` |
| Terminal sessions | `integrations/claude_cli.py`, `api/terminal_routes.py` |
| Workspace paths | `agents/workspace_manager.py` |
| Tasks and events | `memory/task_queue.py` |
| Routes | `api/execution_routes.py`, `api/task_routes.py` |
| Pages | `ExecutionQueue.tsx`, `Tasks.tsx`, `components/TerminalPanel.tsx` |
| Tests | `tests/integration/test_api_workflow.py`, `tests/unit/test_core.py` |

## Keep in mind

- This is not a sandbox. Claude Code runs as your user.
- In manual plans, a session that ends never completes a task by itself.
- By default, one planning session and one task session can run at a time.
- `agents/execution_service.py`, `execution_manager.py` and
  `developer_agent.py` belong to the old SDK path, which is off unless
  `LEGACY_SDK_EXECUTION_ENABLED` is set.
