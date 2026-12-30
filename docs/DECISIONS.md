# Decisions

Newest first: date, choice, reason. Entries up to 30 Dec 2026 were written
afterwards from the code and git history. Dates are commit dates, and the reasons
come from code comments, commit messages and the README.

| Date | Choice | Reason |
| --- | --- | --- |
| 2026-12-31 | Git hooks block commits on local `main` and pushes to it. They are copied into each clone, not linked with `core.hooksPath` | Changes reach `main` through a pull request. Copies work on every branch, including older ones without `.githooks/` |
| 2026-12-30 | A requirements approval covers one exact version, stored in the task database | A later edit must not slip through under an old approval |
| 2026-12-30 | The Orchestrator is ordinary code, not an AI model | The same result always gets the same decision |
| 2026-12-30 | Agents report only to the Orchestrator, which routes each finding by root cause | The agent responsible for the cause fixes it |
| 2026-12-30 | A security gate in code runs after every task | An agent's own report is only a claim |
| 2026-12-24 | Rename from JARVIS to Beta Leonis, moving data at startup and still accepting the old status marker | Existing databases, workspaces and results keep working |
| 2026-12-24 | Run agents in interactive Claude Code sessions. The older SDK path is off by default | A person sees and answers every permission prompt |
| 2026-12-24 | Remove API keys and `CLAUDE_*` variables from Claude Code's environment | Sessions use the subscription login, never a key from `.env` |
| 2026-12-24 | Business planning and requirements use `claude -p` with all tools disabled | These calls only return text, so there is nothing to authorize |
| 2026-12-24 | DevOps tasks are never started automatically | They are sensitive |
| 2026-12-24 | SQLite is the source of truth; the dashboard holds no workflow state | The backend enforces every approval |
