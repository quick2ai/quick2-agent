#!/usr/bin/env bash
# Phase 0 gate: all three packs complete one manual capture of 500 records each.
# Requires: Q2D_DATABASE_URL, BRIGHTDATA_API_KEY, BRIGHTDATA_UNLOCKER_ZONE, BRIGHTDATA_SERP_ZONE.
# Fill config/provider.yaml datasets from `bdata pipelines search` first; null ids fall back to page markdown.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD"

python3 -m q2d.cli migrate
python3 -m q2d.cli packs validate
python3 -m q2d.cli packs sync

for pack in ai-tools-adoption dev-tooling building-automation-energy; do
  echo "== $pack (dry run)"
  python3 -m q2d.cli capture --pack "$pack" --dry-run
done

if [[ "${1:-}" != "--go" ]]; then
  echo
  echo "Dry run only. Re-run with --go to spend. Spend alert \$200, cap \$300 (config/score_defaults.yaml)."
  exit 0
fi

for pack in ai-tools-adoption dev-tooling building-automation-energy; do
  echo "== $pack"
  python3 -m q2d.cli capture --pack "$pack" --max-records 500
  python3 -m q2d.cli labels export --pack "$pack"
done
python3 -m q2d.cli spend
