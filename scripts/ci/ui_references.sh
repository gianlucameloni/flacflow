#!/bin/sh
# Compare the reference screens of a pull request with its base, in the same browser and with the same fonts.
# Usage: ui_references.sh <folder with the base sources> <output folder>   (from frontend, dependencies installed)
# Differences are for the reviewer: a design change is expected to have some. Only a broken run fails.
set -eu
base=$1
out=$2
export FLACFLOW_UI_REFERENCES="$out/before"
mkdir -p "$FLACFLOW_UI_REFERENCES"

[ -e "$base/frontend/node_modules" ] || ln -s "$PWD/node_modules" "$base/frontend/node_modules"
(cd "$base/frontend" && npm run build)
rm -rf dist
cp -R "$base/frontend/dist" dist
# A view that the base does not have leaves no reference. The comparison then reports it as new.
npm run e2e -- ui-visual.spec.ts --grep references --retries 0 --update-snapshots=all || true

npm run build
if npm run e2e -- ui-visual.spec.ts --grep references --retries 0 --update-snapshots=none; then
  echo "No visual differences from the base branch." > "$out/summary.md"
  exit 0
fi
cp -R test-results "$out/differences"
images=$(find "$out/differences" -name '*-actual.png' | sed 's|.*/||; s|-actual.png$||' | sort -u)
if [ -z "$images" ]; then
  echo "The reference screens could not be compared. See the job log." > "$out/summary.md"
  exit 1
fi
{
  echo "Screens that are new or differ from the base branch. Open the ui-references artifact before approving."
  echo
  echo "$images" | sed 's/^/- /'
} > "$out/summary.md"
