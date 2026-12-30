---
name: commit-message
description: Commit message template for this project (area prefix plus an imperative summary). Use WHEN writing, amending or suggesting a git commit message in this repo. It covers the message only and is not permission to commit.
---

# Commit message

Read the staged changes with `git diff --cached` first, and describe what they
actually do.

## Template

```
<area>: <what you did in imperative mood>

<optional body: notes on tricky logic or follow-up TODOs>
```

## Area

The part of the project the commit mainly changes, in lowercase. Use the most
specific one that covers the change.

| Area | Covers |
| --- | --- |
| `api`, `agents`, `orchestration`, `integrations`, `memory`, `config` | The matching folder in `src/beta_leonis/` |
| `dashboard` | `apps/dashboard/` |
| `tests` | `tests/`, when only tests change |
| `docs` | `docs/` and `README.md` |
| `claude` | `CLAUDE.md` and `.claude/` |
| `github` | `.github/` |
| `build` | `pyproject.toml`, lock files and other tooling |

If none fits, use a short, plain name for the part that changed.

## Rules

- Summary: imperative mood ("add", not "added" or "adds"), lowercase after the
  colon except for names, no full stop, no emoji. Keep the whole line within 72
  characters.
- Body: leave it out when the summary says enough. Use it for tricky logic, the
  reason for a choice, or `TODO:` lines for follow-up work. Wrap at 72
  characters and separate it from the summary with a blank line.
- Do not put `#` comment lines in the message. `git commit -m` and `-F` keep
  them.
- Put any required trailers, such as `Co-Authored-By`, last, after a blank line.
- If the summary needs "and" to join unrelated changes, suggest splitting the
  commit.

## Example

```
orchestration: stop the chain when a review reports high risk

The highest risk line counts, not the last one, so a milder line further
down cannot hide a serious finding.

TODO: show the reason on the Execution Queue page.
```
