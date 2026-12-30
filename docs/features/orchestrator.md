# Automatic chain and Orchestrator

In a gated plan, the Architect, Developer, Code Reviewer and QA tasks run by
themselves once the requirements are approved. The Orchestrator checks each
result before the next agent starts.

When a task's session ends:

1. The approved requirements are compared with the approved version.
2. The security gate checks the project files.
3. If the agent reported COMPLETE, the router decides: **advance**, **rework** by
   the responsible agent, or **human**. Otherwise the chain pauses.

## When it waits for you

- A task that reports BLOCKED or FAILED, ends without a COMPLETE line, or was
  stopped by you
- A `CRITICAL` finding, or an incomplete or unclear review
- A security gate finding other than an OWASP code pattern, such as a secret
- The same OWASP code pattern still there after rework
- A task already sent back 3 times (`MAX_REWORK_ROUNDS`)
- Changed requirements, or an agent asking to change them

## Code

| What | Where |
| --- | --- |
| Starting and finishing chain tasks | `agents/auto_chain.py` |
| Next step and your decisions | `orchestration/orchestrator.py` |
| Routing by root cause | `orchestration/routing.py` |
| Security gate | `orchestration/guardrails.py` |
| Approval of an exact version | `orchestration/requirements_approval.py` |
| Gate states and markers | `orchestration/workflow_policy.py` |
| Routes | `api/orchestrator_routes.py` |
| Page | `Orchestrator.tsx` |
| Tests | `tests/integration/test_orchestrator.py`, `test_gated_workflow.py`, and the matching files in `tests/unit/` |

## Keep in mind

- The Orchestrator accepts a decision only if the current step offers it.
  Submitting a result in the Execution Queue skips that check.
- A finding never changes files. It only stops the work or sends it back.
- The security gate uses a small set of code patterns. It is not a full scanner.
