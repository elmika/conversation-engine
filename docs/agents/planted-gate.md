# Planted gate

A **planted gate** proves a new check works: plant a violation, show the check goes red on it
locally and in CI, then revert and show green. The evidence goes in the PR body.

Save each proof's command and raw output in `.notes/<branch>/` as it runs: a restart deletes
scratch folders, and the logs with them.

## A fault in a scratch copy

For a check that a test runs, plant the fault in a copy instead of a commit:

1. Copy the test and the files it reads into a fresh scratch folder. For a copy of the whole repo
   (`make e2e`, `make test-backend`), use `git clone <repo> <scratchpad>/<name>`, not
   `git worktree`: a worktree's `.git` file points at a host path the container can't see, so the
   tests fail on git, not on the fault. Afterwards, run `docker compose down -v --rmi local` in the
   copy, then delete it.
2. Make one replacement. If the text isn't found exactly once, stop: the fault didn't apply.
3. Run the test on the copy, and keep the command and its output.
4. Also run the copy without a fault, which must pass, so a red run means the fault and not the copy.
5. For an intermittent fault, measure the red rate first. Then run the fixed side until that many
   greens in a row would be under 5% likely by luck: 14 runs at a 20% red rate.

## A review rule

For a rule in [review-checklist.md](review-checklist.md) that a reviewer applies by reading:

1. Give a fresh session the diff, the checklist and the issue body without its comments, which may
   name the misses. The rule is proven when each planted miss is marked **must fix**.
2. Then give a fresh session a clean diff, which must bring no must-fix from that rule.

## Steps

1. **Plant.** One violation per check, in throwaway files (a `_planted.py` under `app`, a long
   `_planted_long.py` under `scripts`) or one marked line in a doc ("PLANTED … never merge"). Make each
   plant cross its limit by a margin: ruff counts statements and branches differently from a hand
   count, so run the check and confirm every rule code fires before committing.
2. **If a hook blocks a plant** (the edit guard, the commit backstop), that is the hook working.
   Save the block message to `.notes/<branch>/` as evidence, and keep the rule unchanged. Put the
   plant (or the commit) in a script in `.notes/<branch>/` that applies it exactly once, and give
   the user one short command to run it, `python3 <path>`. Pasted one-liners wrap and break. If no
   hook blocks, record that too.
3. **Local red.** Run `make lint` (and any other check the PR adds), and save the output with
   each rule code and its fix-it line to `.notes/`.
4. **Commit the plants alone**, message `test(gate): planted violations, revert after CI (#…)`.
   Take the prefix from the user's brief before committing; amending a commit later means a new
   SHA in every note that cites it.
5. **The user pushes**, with a plain push first. Pre-push only blocks plants its own checks can see:
   doc references, file length, ruff and the type check.
   - **It blocks the push:** its output is evidence. Then one `--no-verify` push for the planted
     commit only. Record it in the PR body as
     `Decision (<user>): --no-verify for the planted commit's push only, to get the CI red run.`
     with an `Outcome:` line.
   - **It lets the push through** (e.g. a plant only a test catches): `--no-verify` isn't needed.
     Record that the hook passed.
6. **CI red.** `gh run view <id> --json jobs` for the failing steps, `gh run view <id>
   --log-failed` for the lines. Record the run URL and a table: step, plant, what CI printed.
7. **Revert only the planted commit**, as two separate commands: `git revert --no-commit <sha>`,
   then `git commit -F` a message file. Chained in one command, the commit guard blocks them.
   Later fix commits stay. Run `make lint` and `make test-backend`: both green.
8. **The user plain-pushes the revert.** Record the green run URL and its summary lines.

## A workflow that only runs on certain branches

A push runs the workflow file from the pushed commit, so a throwaway branch proves it with the real
token.

1. In a `git clone`, cut `proof/<name>` from the branch tip. Point the trigger at `proof/<name>` and
   add the plant, in one commit.
2. The user pushes from a terminal, and waits for that run to finish before the next push, which
   could cancel it.
3. Add each later state as a new commit on top, never an amend: red again, then the plant removed
   and green.
4. Close any issue the proof opened, with a note saying so. The user deletes the remote branch, in a
   batch with other finished ones.

## While the plants are in

`make test-backend` is red on purpose. The Stop gate blocks on it three times, then only prints one
message per turn until a file changes. Say plainly that it is still failing and that the plants
cause it; there is nothing to fix until the revert.
