#!/bin/bash
# Git guardrails (adapted from mattpocock-skills' git-guardrails-claude-code).
# Change from upstream: patterns only match where git is the command being run (line start or
# after ; & | ( $( ), so a commit message or issue body that merely mentions them isn't blocked.

INPUT=$(cat)
COMMAND=$(echo "$INPUT" | jq -r '.tool_input.command')

S='[[:space:]]'
# Backticks aren't an anchor: in agent commands they're Markdown code spans, not substitution.
GIT="(^|[;&|(]|\\\$\()$S*(sudo$S+)?git($S+-C$S+[^[:space:]]+)?$S+"
ARGS='([^;&|]*[[:space:]])?'
END='([[:space:]);&|]|$)'

DANGEROUS_PATTERNS=(
  "${GIT}push${END}"
  "${GIT}reset$S+${ARGS}--hard"
  "${GIT}clean$S+${ARGS}(-[a-zA-Z]*f|--force)"
  "${GIT}branch$S+${ARGS}-D${END}"
  "${GIT}checkout$S+${ARGS}\.${END}"
  "${GIT}restore$S+${ARGS}\.${END}"
)

for pattern in "${DANGEROUS_PATTERNS[@]}"; do
  if echo "$COMMAND" | grep -qE "$pattern"; then
    echo "BLOCKED: '$COMMAND' matches a dangerous git pattern. The user has prevented you from doing this." >&2
    exit 2
  fi
done

exit 0
