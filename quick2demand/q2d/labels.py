"""Label sheet: 200 hand-labeled records per pack. The classifier quality gate is
intent agreement >= 85% and feature mapping >= 80% against this sheet. Below that,
fix the glossary and the prompt, not the weights.

export: a CSV with the model's labels pre-filled in model_* columns and empty label_* columns.
import: the filled sheet into q2d.label.
agreement: per-pack agreement, intent exact match and feature-set match (plus mean Jaccard).
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from q2d.packs import ROOT

LABELS_DIR = ROOT / "labels"
INTENTS = ["complaint", "praise", "feature_request", "switching", "willingness_to_pay", "workaround", "question", "comparison"]

COLUMNS = ["record_id", "pack_id", "source", "source_target", "source_url", "published_at", "text",
           "model_intent", "model_features", "model_persona", "model_pain_severity",
           "label_intent", "label_features", "label_persona", "label_pain_severity", "label_wtp", "notes"]


def export_sheet(conn, pack_id: str, out: Path | None = None, n: int = 200) -> Path:
    """Stratified by source so review sites and forums are labeled, not only Reddit."""
    rows = conn.execute(
        """WITH ranked AS (
             SELECT v.*, row_number() OVER (PARTITION BY v.source ORDER BY random()) AS rn,
                    count(*) OVER (PARTITION BY v.source) AS n_src
             FROM q2d.voice_record v WHERE v.pack_id = %s AND NOT v.pii_flag)
           SELECT record_id, pack_id, source::text, source_target, source_url, published_at, text,
                  intent::text, features, persona, pain_severity
           FROM ranked
           ORDER BY (rn::numeric / n_src), rn
           LIMIT %s""",
        (pack_id, n),
    ).fetchall()
    out = out or (LABELS_DIR / f"{pack_id}.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for r in rows:
            w.writerow([r[0], r[1], r[2], r[3] or "", r[4], r[5].isoformat() if r[5] else "", (r[6] or "")[:1200].replace("\n", " "),
                        r[7] or "", "|".join(r[8] or []), r[9] or "", "" if r[10] is None else r[10],
                        "", "", "", "", "", ""])
    return out


def import_sheet(conn, path: Path, labeler: str) -> int:
    n = 0
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if not row.get("label_intent"):
                continue
            intent = row["label_intent"].strip()
            if intent not in INTENTS:
                raise ValueError(f"{path.name}: record {row['record_id']}: unknown intent {intent!r}; one of {INTENTS}")
            feats = [x.strip() for x in (row.get("label_features") or "").split("|") if x.strip()]
            pain = row.get("label_pain_severity")
            wtp = (row.get("label_wtp") or "").strip().lower()
            conn.execute(
                """INSERT INTO q2d.label (pack_id, record_id, labeler, intent, features, persona, pain_severity, wtp, notes)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (record_id, labeler) DO UPDATE SET intent = EXCLUDED.intent, features = EXCLUDED.features,
                     persona = EXCLUDED.persona, pain_severity = EXCLUDED.pain_severity, wtp = EXCLUDED.wtp,
                     notes = EXCLUDED.notes, labeled_at = now()""",
                (row["pack_id"], row["record_id"], labeler, intent, feats, (row.get("label_persona") or None),
                 int(pain) if pain not in (None, "") else None,
                 None if wtp == "" else wtp in ("1", "true", "yes", "y"), row.get("notes") or None),
            )
            n += 1
    conn.commit()
    return n


def agreement(conn, pack_id: str) -> dict[str, Any]:
    rows = conn.execute(
        """SELECT l.intent::text, v.intent::text, l.features, v.features, l.persona, v.persona
           FROM q2d.label l JOIN q2d.voice_record v USING (record_id)
           WHERE l.pack_id = %s""",
        (pack_id,),
    ).fetchall()
    n = len(rows)
    if n == 0:
        return {"pack_id": pack_id, "labeled": 0, "note": "no labels yet"}
    intent_ok = sum(1 for r in rows if r[0] == r[1])
    feat_exact = sum(1 for r in rows if set(r[2] or []) == set(r[3] or []))
    jac = []
    for r in rows:
        a, b = set(r[2] or []), set(r[3] or [])
        jac.append(1.0 if not a and not b else len(a & b) / len(a | b))
    persona_ok = sum(1 for r in rows if r[4] and r[4] == r[5])
    res = {
        "pack_id": pack_id, "labeled": n,
        "intent_agreement": round(intent_ok / n, 3),
        "feature_exact_agreement": round(feat_exact / n, 3),
        "feature_mean_jaccard": round(sum(jac) / n, 3),
        "persona_agreement": round(persona_ok / n, 3),
        "gate": {"intent_min": 0.85, "feature_min": 0.80, "min_labeled": 200},
    }
    res["gate_passed"] = n >= 200 and res["intent_agreement"] >= 0.85 and res["feature_mean_jaccard"] >= 0.80
    return res
