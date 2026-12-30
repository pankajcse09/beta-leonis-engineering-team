# Agent Workflow map

An animated map of one plan: each agent, its state and every handoff. It has a
live view, a replay of recorded events, and a demo that never contacts the API.
The [README](../../README.md#watching-the-agents-work) explains the colours and
states.

## Code (in `apps/dashboard/src/`)

| What | Where |
| --- | --- |
| Page | `pages/AgentWorkflow.tsx` |
| Drawing and animation | `components/workflow/` |
| Agents and graph | `lib/workflow/agents.ts`, `lib/workflow/graph.ts` |
| Replay | `lib/workflow/replay.ts` |
| Live polling (every 1.5 seconds) | `lib/workflow/useLivePlan.ts` |
| Tests | `__tests__/AgentWorkflow.test.tsx` |

## Keep in mind

- The map only shows state. It never starts or approves anything.
- Replay reads the plan's stored events, so changing event types in the backend
  can affect it.
