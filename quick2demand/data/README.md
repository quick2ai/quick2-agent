# data/

Captured records never leave the tailnet (PRD: Costs and operations, Access). This directory
is git-ignored. On the quick2ai server it holds:

- `snapshot-2026-11-03/records.json`, `themes.json`: the Nov 3 vertical-slice seed (117 records, 18 themes)
- `raw/`: provider payloads from capture runs, kept 180 days

Load the seed with `python3 -m q2d.cli import-snapshot data/snapshot-2026-11-03/records.json data/snapshot-2026-11-03/themes.json`.
