#!/usr/bin/env bash
# Run the browser tests against a throwaway stack (docker-compose.e2e.yml), then remove it.
# Called by `make e2e`, locally and in CI. No LLM calls, no API keys, no host ports.
# The HTML report, and a trace for each failed test, land in e2e-output/.
# The last line always gives the result: "Browser tests: PASS", or FAILED and the step it failed in.
set -euo pipefail
cd "$(dirname "$0")/.."

step="building the images"

compose() { docker compose -f docker-compose.e2e.yml "$@"; }

cleanup() {
  local status=$?
  trap '' INT TERM # a second Ctrl-C must not leave containers behind
  if [ "$status" -ne 0 ]; then
    echo "=== API and frontend logs"
    compose logs --no-color api frontend || true
  fi
  compose cp tests:/app/e2e-output . >/dev/null 2>&1 || true
  if ! compose down -v --remove-orphans && [ "$status" -eq 0 ]; then
    status=1
    step="removing the stack (the tests passed)"
  fi
  if [ "$status" -eq 0 ]; then
    echo "Browser tests: PASS"
  else
    echo "Browser tests: FAILED while $step (exit $status)"
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Docker's built-in builder carries the context's name. A custom one (docker-container driver)
# would export the 2 GB Playwright image as a tarball on every run.
BUILDX_BUILDER="${BUILDX_BUILDER:-$(docker context show)}"
export BUILDX_BUILDER

rm -rf e2e-output
compose build
step="running the tests, or starting the stack for them"
# Waits for the API and the frontend to be healthy, then exits with the tests' own status.
compose up --exit-code-from tests --no-log-prefix tests
