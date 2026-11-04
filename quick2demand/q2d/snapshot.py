"""Import the Nov 3, 2026 vertical-slice snapshot (records.json, themes.json from the
Quick2Demand dashboard artifact) so Phase 0 starts with real, classified records.

Provenance: 117 public posts captured by web search in two passes on Nov 3 and classified by
Claude (second-pass tier). The snapshot carries evidence quotes, not full post bodies, so
`text` is the quote and `raw.snapshot` marks the row. Themes land with human_reviewed = false:
clustering was by hand, so the 10-minute review still has to happen before they show.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from q2d.capture import simhash

CAPTURED_AT = datetime(2026, 11, 3, 23, 0, tzinfo=timezone.utc)

# snapshot persona -> pack persona id (None drops the persona, keeps the record)
PERSONA_MAP = {
    "integrator": "controls_contractor_si",
    "owner_asset_manager": "building_owner_asset_manager",
    "unknown": None,
}


def _rows(path: Path) -> list[dict]:
    data = json.loads(path.read_text())
    return data if isinstance(data, list) else data.get("rows") or data.get("data") or data.get("results")


def import_snapshot(conn, records_path: Path, themes_path: Path) -> tuple[int, int]:
    themes = _rows(themes_path)
    records = _rows(records_path)
    known_personas = {(r[0], r[1]) for r in conn.execute("SELECT pack_id, persona_id FROM q2d.pack_persona")}

    n_theme = 0
    for t in themes:
        conn.execute(
            """INSERT INTO q2d.theme (theme_id, pack_id, label, description, human_reviewed)
               VALUES (%s, %s, %s, %s, false)
               ON CONFLICT (theme_id) DO UPDATE SET label = EXCLUDED.label, pack_id = EXCLUDED.pack_id""",
            (t["theme_id"], t["pack"], t["label"], f"Imported from the Nov 3, 2026 vertical slice (status then: {t.get('status')})."),
        )
        n_theme += 1

    n_rec = 0
    unknown: set[tuple[str, str]] = set()
    for r in records:
        persona = PERSONA_MAP.get(r.get("persona"), r.get("persona"))
        if persona and (r["pack"], persona) not in known_personas:
            unknown.add((r["pack"], persona))
            persona = None
        text = r.get("text") or r.get("evidence_quote") or ""
        pub = r.get("published_at")
        published_at = datetime.fromisoformat(pub).replace(tzinfo=timezone.utc) if pub else None
        products = [p.strip() for p in str(r.get("products") or "").split(",") if p.strip()]
        features = [f.strip() for f in str(r.get("features") or "").split(",") if f.strip()]
        conn.execute(
            """INSERT INTO q2d.voice_record
                 (record_id, pack_id, source, source_target, source_url, published_at, captured_at, text, products, features,
                  intent, sentiment, pain_severity, persona, company_size_hint, evidence_quote, names_a_solution,
                  confidence, model_used, theme_id, dedupe_hash, raw)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (record_id) DO NOTHING""",
            (r["record_id"], r["pack"], r["source"], r.get("source_target"), r["source_url"], published_at, CAPTURED_AT,
             text[:4000], products, features, r.get("intent"), r.get("sentiment"), r.get("pain_severity"), persona,
             r.get("company_size") or "unknown", (r.get("evidence_quote") or "")[:300] or None,
             str(r.get("names_a_solution")).lower() == "true", None, r.get("model_used"), r["theme_id"],
             simhash(text or r["source_url"]), json.dumps({"snapshot": "2026-11-03", "theme_label": r.get("theme")})),
        )
        n_rec += 1
    conn.commit()
    if unknown:
        print("personas not in pack (record kept, persona dropped): " + ", ".join(f"{p}:{x}" for p, x in sorted(unknown)))
    return n_rec, n_theme
