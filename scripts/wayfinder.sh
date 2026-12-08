#!/bin/sh
# Wayfinder map helpers for this repo's GitHub tracker (see docs/agents/issue-tracker.md).
#
#   scripts/wayfinder.sh frontier <map>
#       Open child tickets of the map: number, title, open blockers, assignee, type label.
#       The frontier is the rows with 0 blockers and no assignee.
#   scripts/wayfinder.sh decide <map> <ticket> <resolution-file> "<gist>"
#       Post the resolution comment, close the ticket, and append
#       "- [<title>](<url>): <gist>" as the last line of the map's "## Decisions so far".
set -eu
REPO=elmika/conversation-engine

case "${1:-}" in
frontier)
  gh api "repos/$REPO/issues/$2/sub_issues" --paginate --jq '.[] | select(.state=="open")
    | [.number, .title, .issue_dependencies_summary.blocked_by,
       ((.assignees | map(.login) | join(",")) // ""),
       (.labels | map(.name) | join(","))] | @tsv'
  ;;
decide)
  map=$2 ticket=$3 resolution=$4 gist=$5
  title=$(gh issue view "$ticket" --repo "$REPO" --json title --jq .title)
  url=$(gh issue view "$ticket" --repo "$REPO" --json url --jq .url)
  gh issue comment "$ticket" --repo "$REPO" --body-file "$resolution" >/dev/null
  gh issue close "$ticket" --repo "$REPO" >/dev/null
  tmp=$(mktemp)
  gh issue view "$map" --repo "$REPO" --json body --jq .body |
    LINE="- [$title]($url): $gist" awk '
      /^$/ { blank++; next }
      /^## / && in_dec { print ENVIRON["LINE"]; done = 1 }
      { for (; blank > 0; blank--) print ""; print }
      /^## / { in_dec = ($0 == "## Decisions so far") }
      END { if (in_dec && !done) print ENVIRON["LINE"]; for (; blank > 0; blank--) print "" }
    ' >"$tmp"
  gh issue edit "$map" --repo "$REPO" --body-file "$tmp" >/dev/null
  rm -f "$tmp"
  echo "Closed #$ticket and added it to the map's Decisions so far."
  ;;
*)
  sed -n '2,10p' "$0"
  exit 1
  ;;
esac
