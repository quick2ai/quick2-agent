# Quick2Demand

Demand intelligence engine. Public complaints and praise in, ranked and evidence-backed build
decisions out, then working backwards into PR/FAQs and validation tests.

Spec: [PRD v0.1](https://claude.ai/artifact/MThN5gucgjNL29JHh7chDd) (also in Notion under Quick2AI).
Working name only. Trademark check before anything ships.

## Phase 0 (this repo state)

| Deliverable | Where | Status |
|---|---|---|
| Three pack YAMLs (1, 1b, 2) | `packs/` | Done, validated, synced |
| Voice Record and Theme tables | `db/migrations/0001_init.sql` | Done, applied on Postgres 16 + pgvector |
| Opportunity Score, gate, status, history, spike alert | `db/migrations/0002_score_views.sql` | Done, tested |
| Score config | `config/score_defaults.yaml` | Done |
| Data provider with spend alert | `config/provider.yaml`, `q2d/providers/brightdata.py` | Code done; needs account + API key |
| 500-record manual capture per pack | `q2d/capture.py`, `scripts/phase0_capture.sh` | Dry run works; live run blocked on key |
| 200-record label sheet | `q2d/labels.py`, `labels/` | Template + seed from the Nov 3 snapshot |

Phase 0 is done when all three packs complete one manual capture of 500 records each.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
export Q2D_DATABASE_URL=postgresql://quick2demand:***@<quick2ai server over Tailscale>:5432/quick2demand
export PYTHONPATH=$PWD

python3 -m q2d.cli migrate            # db/migrations, once each
python3 -m q2d.cli packs validate     # packs/*.yaml against packs/_schema.json
python3 -m q2d.cli packs sync         # upsert packs into Postgres
python3 -m q2d.cli import-snapshot data/snapshot-2026-11-03/records.json data/snapshot-2026-11-03/themes.json
python3 -m q2d.cli score              # ranked themes, gate, status
python3 -m q2d.cli labels export --pack ai-tools-adoption
```

Capture needs Bright Data:

```bash
export BRIGHTDATA_API_KEY=... BRIGHTDATA_UNLOCKER_ZONE=... BRIGHTDATA_SERP_ZONE=...
scripts/phase0_capture.sh          # dry run: plans queries, spends nothing
scripts/phase0_capture.sh --go     # live: 500 records per pack, alert at $200, stop at $300
```

Before the first live run: fill `config/provider.yaml` `datasets:` from `bdata pipelines search`
(never guess a dataset id), and verify `unit_cost_usd` against current rates.

## Layout

```
packs/            one YAML per pack + _schema.json      (unit of configuration and sale)
config/           score_defaults.yaml, provider.yaml
db/migrations/    0001 schema, 0002 scoring
q2d/              packs.py (loader), capture.py, labels.py, snapshot.py, providers/brightdata.py, cli.py
labels/           label sheets (200 records per pack)
tests/            pack validation, capture units, scoring against a disposable Postgres
```

## Rules that the code enforces

- Every record has a `source_url`. No quote without a link.
- Raw handles are never stored; `author_hash` only.
- Themes below the evidence gate never appear on Top Opportunities; `pii_flag` quotes never surface.
- Spend: alert at $200 month to date, hard stop at $300. Two consecutive failed runs pause the pack.
- Weights per pack must sum to 1. Building Automation shifts weight to Intensity and WTP, gate 15 records.
- Building Automation pack: public data only. Nothing from Siemens internal systems.

## Tests

```bash
createdb quick2demand_test
Q2D_TEST_DATABASE_URL=postgresql://localhost/quick2demand_test python3 -m pytest -q
```
