---
description: Review, test, push the current feature branch, open a PR, and merge it only if review and tests are clean
---
Ship the current feature branch. Stop and report at the first failure.
1. Refuse if on `main`. Show `git status` and `git diff --stat` (not the full diff).
2. Use the `test-runner` subagent. If anything fails, stop and report.
3. Use the `code-reviewer` subagent on the diff against main. If there is any BLOCKER, stop and report it. Fix SHOULD FIX items if small, then re-run steps 2 and 3 once.
4. Commit with a clear message, `git push -u origin <branch>`, then `gh pr create` with: what changed, why, tests run, reviewer verdict, and a rough cost/token note.
4b. List any evidence screenshots still pending (from evidence/INDEX.md) in the PR description.
5. If tests are green and the reviewer found no blockers, run `gh pr merge --squash --delete-branch`, then `git switch main && git pull`. Otherwise leave the PR open and tell me why.
Never force-push. Never push to main directly. Never include .env or database files in a commit.
