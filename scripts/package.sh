#!/usr/bin/env bash
# Build dist/slop-to-gold.skill (a zip with the skill folder at its top level) for uploading to Claude.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$root/dist"
rm -f "$root/dist/slop-to-gold.skill"
(cd "$root/skill" && zip -rq "$root/dist/slop-to-gold.skill" slop-to-gold -x '*/__pycache__/*' '*.pyc' '*/.DS_Store')
echo "$root/dist/slop-to-gold.skill"
