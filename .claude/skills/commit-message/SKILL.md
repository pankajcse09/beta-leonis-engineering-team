---
name: commit-message
description: Commit message template for this project (gitmoji plus a short imperative summary). Use WHEN writing, amending or suggesting a git commit message in this repo. It covers the message only and is not permission to commit.
---

# Commit message

Read the staged changes with `git diff --cached` first, and describe what they
actually do.

## Template

```
<emoji> <imperative summary, max 50 chars>

<optional body: context, reasoning, or edge cases, wrapped at 72 chars>
```

## Emoji

Use the emoji character, not the `:code:`. Pick one, for the main purpose of
the commit.

| Emoji | Code | Use for |
| --- | --- | --- |
| ✨ | `:sparkles:` | New feature |
| 🐛 | `:bug:` | Bug fix |
| ♻️ | `:recycle:` | Refactor code |
| ⚡ | `:zap:` | Performance improvement |
| 📝 | `:memo:` | Documentation |
| ✅ | `:white_check_mark:` | Add or update tests |
| 🔧 | `:wrench:` | Configuration files |
| 🔥 | `:fire:` | Remove code or files |

If none fits exactly, use the closest one.

## Rules

- Summary: imperative mood ("Add", not "Added" or "Adds"), no full stop, at
  most 50 characters after the emoji.
- Body: leave it out when the summary says enough. Otherwise explain why, not a
  file-by-file list. Separate it from the summary with a blank line.
- Do not put `#` comment lines in the message. `git commit -m` and `-F` keep
  them.
- Put any required trailers, such as `Co-Authored-By`, last, after a blank line.
- If the summary needs "and" to join unrelated changes, suggest splitting the
  commit.

## Example

```
🐛 Stop the chain when a review reports high risk

The next task started before anyone could read the findings. Pause the
plan so a person decides whether to continue.
```
