#!/bin/bash
# Keep the Kodi repo-scripts submission tidy around the submitter action:
#   rename-open <tag>  give our open service.upnext PR for an older version this version's title and news.
#                      The submitter then pushes into it, so Kodi's review stays in one place
#   verify <tag>       check that the submitted branch carries this version and that its PR is open
# Run it from the add-on's folder, as rename-open reads the news from addon.xml.
# Needs GH_TOKEN and GH_USERNAME (the account the submitter pushes from). DRY_RUN=1 only prints.
set -euo pipefail

REPO=xbmc/repo-scripts
TITLE_PREFIX='[service.upnext@matrix]'
BRANCH='service.upnext@matrix'

action=${1:?usage: $0 rename-open|verify <tag>}
tag=${2:?usage: $0 rename-open|verify <tag>}
version=${tag#v}

open_prs() {
    gh pr list --repo "$REPO" --author "$GH_USERNAME" --state open --json number,title \
        --jq ".[] | select(.title | startswith(\"$TITLE_PREFIX \")) | \"\(.number) \(.title)\""
}

# Print the given PR description, from the submitter's template, with this version and the news in addon.xml
updated_body() {
    BODY=$1 VERSION=$version python3 - <<'EOF'
import os
import re
import xml.etree.ElementTree as ElementTree

news = ElementTree.parse('addon.xml').getroot().findtext('.//news').strip()
body = os.environ['BODY'].replace('\r\n', '\n')
body = re.sub(r'(- Version number: ).*', lambda match: match.group(1) + os.environ['VERSION'], body, count=1)
print(re.sub(r'(### Description of changes:\n).*?(?=### Checklist:)', lambda match: '%s\n%s\n\n' % (match.group(1), news),
             body, count=1, flags=re.DOTALL))
EOF
}

case "$action" in
    rename-open)
        open_prs | while read -r number title; do
            if [ "$title" = "$TITLE_PREFIX $version" ]; then
                echo "Keeping #$number, it is already for $version"
                continue
            fi
            echo "Renaming #$number ($title) to $version"
            # Two steps, so that a failed read stops here instead of emptying the description
            body=$(gh api "repos/$REPO/pulls/$number" --jq .body)
            body=$(updated_body "$body")
            if [ "${DRY_RUN:-}" = 1 ]; then
                echo "$body"
            else
                gh api -X PATCH "repos/$REPO/pulls/$number" -f title="$TITLE_PREFIX $version" -f body="$body" --silent
            fi
        done
        ;;
    verify)
        # The submitter hides git errors, and once left the branch on an older version while still opening a PR
        for attempt in 1 2 3; do
            # A temporary GitHub error counts as a mismatch, so it gets the same retries
            submitted=$(gh api "repos/$GH_USERNAME/repo-scripts/contents/service.upnext/addon.xml?ref=$BRANCH" --jq .content \
                | base64 -d | sed -n 's/^<addon id="service.upnext" name="Up Next" version="\([^"]*\)".*/\1/p') || submitted=
            pr=$(open_prs | awk -v t="$TITLE_PREFIX $version" 'substr($0, index($0, " ") + 1) == t {print $1}') || pr=
            echo "Submitted addon.xml version: ${submitted:-none}, open PR for $version: ${pr:-none}"
            if [ "$submitted" = "$version" ] && [ -n "$pr" ]; then
                echo "Kodi submission OK: https://github.com/$REPO/pull/$pr"
                exit 0
            fi
            [ "$attempt" = 3 ] || sleep 20
        done
        echo "::error::The Kodi submission does not match $tag; check $GH_USERNAME/repo-scripts@$BRANCH and the PRs on $REPO"
        exit 1
        ;;
    *)
        echo "Unknown action: $action" >&2
        exit 2
        ;;
esac
