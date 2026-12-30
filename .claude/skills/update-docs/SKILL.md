---
name: update-docs
description: Checklist for keeping docs in step with the code. Use WHEN a code change is finished and tested but not yet committed, or when asked to check whether the docs are current.
---

# Update docs

## 1. Find what changed

- `git status --short` (read new untracked files too; git diff omits them)
- `git diff $(git merge-base origin/main HEAD)` (committed and uncommitted work)

## 2. Update only what the change affects

| Change | Update |
| --- | --- |
| Feature added, changed or removed | docs/features/ and docs/INDEX.md |
| Structure or data flow changed | docs/ARCHITECTURE.md |
| Product agent or handoff changed | docs/AGENTS-AND-HANDOFFS.md |
| Setup, run or test command changed | docs/RUNBOOK.md and CLAUDE.md |
| Important choice made | docs/DECISIONS.md (date, choice, reason) |
| Gap found or fixed | docs/KNOWN-GAPS.md |
| Anything the README describes changed | README.md |
| Repeated workflow changed | the matching skill in .claude/skills/ |
| Helper's role or tools changed | .claude/agents/ |
| Project-wide rule changed | CLAUDE.md |

"Product agents" are the ones Beta Leonis runs (src/beta_leonis/agents/).
"Helpers" are the Claude Code agents in .claude/agents/.

If nothing is affected, change nothing and say "No docs update needed".

## 3. Rules

- Check facts against the code. Correct or remove old text; do not just add
  more. Do not rewrite sections that are still right.
- Keep CLAUDE.md under 100 lines. Move details to docs/.
- Docs updates go in the same branch and PR as the code change.
- CLAUDE.md, skills and agents affect future behaviour: show the user the diff
  and wait for approval before saving. Normal docs/ and README.md updates need
  no approval.

## 4. Finish with one line

- `Docs updated: <files>`
- `No docs update needed: <reason>`
