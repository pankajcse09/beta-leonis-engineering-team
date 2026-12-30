---
name: add-feature
description: Steps from plan to pull request for this project. Use WHEN adding, changing or removing a feature, or fixing a bug, in the Beta Leonis backend or dashboard. Not for questions, reviews or docs-only edits.
---

# Add a feature

1. **Plan.** Read CLAUDE.md, the related page in docs/features/ and the code
   involved. Show the plan: goal, files to change, tests, risks. Wait for approval.
2. **Branch.** Never work on main. Leave unrelated uncommitted changes alone.
   `git fetch origin`
   `git switch -c feature/DD-MMM-YYYY-SHORT-NAME origin/main`
   (example: feature/30-DEC-2026-ORCHESTRATOR-GUARDRAILS)
3. **Build.** Make the smallest change that meets the plan. Backend code is in
   src/beta_leonis/, dashboard code in apps/dashboard/src/. Add or update tests
   in tests/unit/, tests/integration/ or apps/dashboard/src/__tests__/.
4. **Test.** Run the checks for each side you changed, or both if the API changed.
   - Backend, from the repo root:
     `uv run python -m unittest discover -s tests -t .`
   - Dashboard, from apps/dashboard:
     `npm run lint`, `npm run build` (includes the type check), `npm test`
5. **Review.** Give the code-reviewer agent the diff and file paths. Check its
   findings, fix the real ones and rerun the affected tests.
6. **Docs.** Run the dev-docs-keeper agent. If it proposes changes to CLAUDE.md,
   skills or agents, show the diff and wait for approval before saving.
7. **Pull request.** Check `git status` and `git diff`. Stage only files that
   belong to this change, never .env, data/ or workspaces/. Write the message
   with the commit-message skill. Commit, push the branch and open a PR to main
   covering what changed, why, test results and risks. Open it as a draft if a
   check fails or could not run. Do not merge.

End with the PR link, the test results and the "Docs updated" or
"No docs update needed" line.
