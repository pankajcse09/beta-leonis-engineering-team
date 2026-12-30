# Planning and approval

Turns a project description into a checked task plan that you approve.

1. Plan Builder creates `workspaces/planning-<id>/` with `CLAUDE_TASK.md`.
2. Claude Code writes `plan.json` there, in a session without Bash or web access.
3. Import validates the plan, prefixes the task IDs and saves the tasks.
4. The plan waits at the approval gate. Approving queues tasks but runs nothing.

## Code

| What | Where |
| --- | --- |
| Planning sessions and import | `orchestration/planning_service.py` |
| Plan format and checks | `orchestration/planning_models.py`, `orchestration/validator.py` |
| Approval gate (LangGraph) | `orchestration/graph.py`, `orchestration/runtime.py` |
| Routes | `api/orchestration_routes.py` |
| Pages | `PlanBuilder.tsx`, `Plans.tsx`, `ApprovalCenter.tsx` |
| Tests | `tests/integration/test_api_workflow.py`, `test_delete_plan.py`, `tests/unit/test_core.py` |

## Keep in mind

- An invalid `plan.json` stays on disk with its errors, so it can be fixed and
  checked again.
- `DEFAULT_WORKFLOW_MODE` decides whether an imported plan is gated or manual.
- Deleting a plan removes its records but keeps its workspace files.
