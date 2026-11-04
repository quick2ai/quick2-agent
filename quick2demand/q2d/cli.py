"""q2d command line.

  q2d migrate                      apply db/migrations
  q2d packs validate               validate packs/*.yaml, no database
  q2d packs sync                   upsert packs into Postgres
  q2d capture --pack <id> [...]    manual capture through the provider (Phase 0: 500 records per pack)
  q2d import-snapshot <records.json> <themes.json>   load the Nov 3 vertical-slice snapshot
  q2d score [--snapshot]           print theme scores; --snapshot writes theme_score_history
  q2d labels export --pack <id>    write the 200-record label sheet CSV
  q2d labels import <csv>          load a filled label sheet
  q2d labels agreement --pack <id> classifier vs. label agreement (intent, features)
  q2d spend                        month-to-date spend per pack against the alert and cap
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from q2d import db, packs


def cmd_migrate(a):
    with db.connect() as conn:
        applied = db.migrate(conn)
    print("applied: " + (", ".join(applied) if applied else "nothing new"))


def cmd_packs(a):
    if a.action == "validate":
        ok = True
        for p in sorted(packs.PACKS_DIR.glob("*.yaml")):
            if p.name.startswith("_"):
                continue
            try:
                pk = packs.load_pack(p)
                print(f"ok   {pk.pack_id:<28} v{pk.spec['version']} {pk.spec['status']}  sha256={pk.sha256[:12]}")
            except ValueError as e:
                ok = False
                print(f"FAIL {e}")
        sys.exit(0 if ok else 1)
    with db.connect() as conn:
        ids = packs.sync(conn)
    print("synced: " + ", ".join(ids))


def cmd_capture(a):
    from q2d import capture
    with db.connect() as conn:
        capture.run_manual(conn, pack_id=a.pack, max_records=a.max_records, sources=a.source, dry_run=a.dry_run)


def cmd_import_snapshot(a):
    from q2d import snapshot
    with db.connect() as conn:
        n_rec, n_theme = snapshot.import_snapshot(conn, Path(a.records), Path(a.themes))
    print(f"imported {n_rec} records, {n_theme} themes")


def cmd_score(a):
    with db.connect() as conn:
        if a.snapshot:
            n = conn.execute("SELECT q2d.snapshot_theme_scores()").fetchone()[0]
            conn.commit()
            print(f"snapshot: {n} theme rows written to theme_score_history")
        rows = conn.execute(
            """SELECT pack_id, label, opportunity_score, record_count, source_count, persona_count, wtp_count,
                      evidence_gate_passed, status
               FROM q2d.theme_score_current ORDER BY opportunity_score DESC"""
        ).fetchall()
    print(f"{'score':>6}  {'pack':<28} {'n':>3} {'src':>3} {'per':>3} {'wtp':>3} gate  status    label")
    for r in rows:
        print(f"{r[2]:>6}  {r[0]:<28} {r[3]:>3} {r[4]:>3} {r[5]:>3} {r[6]:>3} {'PASS' if r[7] else '----'}  {r[8]:<9} {r[1]}")


def cmd_labels(a):
    from q2d import labels
    with db.connect() as conn:
        if a.action == "export":
            path = labels.export_sheet(conn, a.pack, Path(a.out) if a.out else None, n=a.n)
            print(f"wrote {path}")
        elif a.action == "import":
            n = labels.import_sheet(conn, Path(a.file), labeler=a.labeler)
            print(f"imported {n} labels")
        else:
            print(json.dumps(labels.agreement(conn, a.pack), indent=2))


def cmd_spend(a):
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT month, pack_id, cost_usd, records_new, usd_per_1000_records FROM q2d.spend_month WHERE month = date_trunc('month', now())::date ORDER BY pack_id NULLS LAST"
        ).fetchall()
    from q2d.packs import load_defaults
    spend = load_defaults()["spend"]
    for m, pack, cost, n, per_k in rows:
        print(f"{m}  {pack or 'TOTAL':<28} ${cost:>8.2f}  {n:>6} new  {('$'+str(per_k)+'/1k') if per_k else ''}")
    total = next((r[2] for r in rows if r[1] is None), 0)
    if total >= spend["monthly_cap_usd"]:
        print(f"CAP REACHED: ${total:.2f} >= ${spend['monthly_cap_usd']}: captures are paused")
    elif total >= spend["alert_usd"]:
        print(f"ALERT: ${total:.2f} >= ${spend['alert_usd']}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="q2d", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate").set_defaults(fn=cmd_migrate)
    sp = sub.add_parser("packs"); sp.add_argument("action", choices=["validate", "sync"]); sp.set_defaults(fn=cmd_packs)
    sp = sub.add_parser("capture")
    sp.add_argument("--pack", required=True); sp.add_argument("--max-records", type=int, default=500)
    sp.add_argument("--source", action="append", help="limit to these sources (repeatable)")
    sp.add_argument("--dry-run", action="store_true", help="plan the queries, call nothing, spend nothing")
    sp.set_defaults(fn=cmd_capture)
    sp = sub.add_parser("import-snapshot"); sp.add_argument("records"); sp.add_argument("themes"); sp.set_defaults(fn=cmd_import_snapshot)
    sp = sub.add_parser("score"); sp.add_argument("--snapshot", action="store_true"); sp.set_defaults(fn=cmd_score)
    sp = sub.add_parser("labels"); sp.add_argument("action", choices=["export", "import", "agreement"])
    sp.add_argument("--pack"); sp.add_argument("--out"); sp.add_argument("--n", type=int, default=200)
    sp.add_argument("file", nargs="?"); sp.add_argument("--labeler", default="levi"); sp.set_defaults(fn=cmd_labels)
    sub.add_parser("spend").set_defaults(fn=cmd_spend)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
