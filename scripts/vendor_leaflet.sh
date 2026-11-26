#!/usr/bin/env bash
# Copies Leaflet 1.9.4 (BSD-2-Clause) into ui/static/vendor/leaflet/ so the page loads NO script from a CDN (CSP script-src 'self').
# Run once, from the repo root:  bash scripts/vendor_leaflet.sh
# Source: the official release on unpkg (the npm package "leaflet"). It then checks the version header and prints sha256 sums to paste into docs/fleet-map.md.
set -euo pipefail
V=1.9.4
D="ui/static/vendor/leaflet"
mkdir -p "$D/images"
for f in leaflet.js leaflet.css images/marker-icon.png images/marker-icon-2x.png images/marker-shadow.png images/layers.png images/layers-2x.png; do
  curl -fsSL "https://unpkg.com/leaflet@$V/dist/$f" -o "$D/$f"
done
curl -fsSL "https://raw.githubusercontent.com/Leaflet/Leaflet/v$V/LICENSE" -o "$D/LICENSE"
head -c 200 "$D/leaflet.js" | grep -q "Leaflet $V" || { echo "version header is not Leaflet $V: delete $D and stop"; exit 1; }
grep -q "BSD 2-Clause" "$D/LICENSE" || { echo "licence file is not BSD-2: stop"; exit 1; }
( cd "$D" && shasum -a 256 leaflet.js leaflet.css LICENSE )
echo "Leaflet $V vendored. Restart the app and open Ops > Fleet map."
