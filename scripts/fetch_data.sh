#!/usr/bin/env sh
# Download the open source datasets into data/raw/ (only needed to rebuild data/borderless.rl).
set -eu
cd "$(dirname "$0")/.."
mkdir -p data/raw
base=https://raw.githubusercontent.com
curl -fsSL -o data/raw/passport-index-tidy-iso2.csv "$base/imorte/passport-index-data/main/passport-index-tidy-iso2.csv"
curl -fsSL -o data/raw/passport-index-tidy.csv "$base/imorte/passport-index-data/main/passport-index-tidy.csv"
curl -fsSL -o data/raw/airline_routes.json "$base/Jonty/airline-route-data/main/airline_routes.json"
echo "downloaded to data/raw/"
