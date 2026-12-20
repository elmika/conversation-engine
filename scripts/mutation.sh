#!/usr/bin/env bash
# `make mutation`: build the test image, run mutmut in it, score the result (mutation_score.py).
#
# The last line always says how it ended, so a run that broke before scoring can't pass for a quiet
# one (#109: it was broken for two days and nobody noticed):
#   Mutation testing: PASS        exit 0
#   Mutation testing: BELOW BAR   exit 3
#   Mutation testing: CRASHED     any other exit: there is no score
set -uo pipefail
cd "$(dirname "$0")/.."

IMAGE="${IMAGE:-conversation-engine}"
step="building the image"

finish() {
  local status=$? result
  case "$status" in
    0) result="PASS" ;;
    3) result="BELOW BAR (see the score above)" ;;
    *) result="CRASHED while $step (exit $status). Nothing was scored: fix the error above" ;;
  esac
  if [ "$status" -ne 0 ] && [ -n "${GITHUB_ACTIONS:-}" ]; then
    echo "::error title=Mutation testing::$result"
  fi
  echo "Mutation testing: $result"
  exit "$status"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

docker build -t "$IMAGE" . || exit 1

step="running mutmut or scoring it"
# mutmut's own exit code is never passed on: it could be the scorer's 3.
docker run --rm "$IMAGE" sh -c '
  mutmut run --max-children 4 > /tmp/mutmut-run.log 2>&1 || { tail -60 /tmp/mutmut-run.log; exit 1; }
  python scripts/mutation_score.py'
