# Planted gate

A **planted gate** proves a new check works: plant a violation, show the check goes red on it
locally and in CI, then revert and show green. The evidence goes in the PR body.

## Steps

1. **Plant.** One violation per check, in throwaway files (a `_planted.py` under `app`, a long
   `_planted_long.py` under `scripts`) or one marked line in a doc ("PLANTED … never merge"). Make each
   plant cross its limit by a margin: ruff counts statements and branches differently from a hand
   count, so run the check and confirm every rule code fires before committing.
2. **If a hook blocks a plant** (the edit guard, the commit backstop): stop and ask the user. Keep
   the plant where it is and the rule unchanged. Record the block, or its absence, as evidence.
3. **Local red.** Run `make lint` (and any other check the PR adds), and save the output with
   each rule code and its fix-it line to `.notes/`.
4. **Commit the plants alone**, message `test(gate): planted violations, revert after CI (#…)`.
   Take the prefix from the user's brief before committing; amending a commit later means a new
   SHA in every note that cites it.
5. **The user pushes.** First a plain push: pre-push should block it, and its output is evidence.
   Then one `--no-verify` push for the planted commit only. Record it in the PR body as
   `Decision (<user>): --no-verify for the planted commit's push only, to get the CI red run.`
   with an `Outcome:` line.
6. **CI red.** `gh run view <id> --json jobs` for the failing steps, `gh run view <id>
   --log-failed` for the lines. Record the run URL and a table: step, plant, what CI printed.
7. **Revert only the planted commit** (`git revert --no-commit <sha>`, then `git commit -F` a
   message file). Later fix commits stay. Run `make lint` and `make test-backend`: both green.
8. **The user plain-pushes the revert.** Record the green run URL and its summary lines.

## While the plants are in

`make test-backend` is red on purpose, and the Stop gate blocks on it every turn. Say plainly that
it is still failing and that the plants cause it; there is nothing to fix until the revert.
