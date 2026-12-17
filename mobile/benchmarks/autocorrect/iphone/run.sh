#!/bin/bash
set -euo pipefail
project=${1:?Supply the path to Comparison.xcodeproj}
device=${2:?Supply the test iPhone identifier}
team=${3:?Supply the development team ID or --simulator}
platform=iOS
set -- "DEVELOPMENT_TEAM=$team"
if [[ "$team" == --simulator ]]; then
  platform="iOS Simulator"
  set --
fi
dir=$(dirname "$project")
log=$(mktemp "$dir/run.XXXXXX")
echo "Log in $log"
xcodebuild test -project "$project" -scheme Comparison -destination "platform=$platform,id=$device" \
  -derivedDataPath "$dir/Build" -parallel-testing-enabled NO \
  "$@" 2>&1 | tee "$log"
node "$(dirname "$0")/score-run.cjs" "$dir/items.json" "$log"
