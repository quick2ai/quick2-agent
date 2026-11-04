"""Pack loader: validate packs/*.yaml against packs/_schema.json and upsert into Postgres.

A pack is the unit of configuration, onboarding, and sale. The engine never changes per
vertical; only the pack does. Defaults for score weights and the gate come from
config/score_defaults.yaml and are applied before validation so a pack may omit them.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parent.parent
PACKS_DIR = ROOT / "packs"
SCHEMA_PATH = PACKS_DIR / "_schema.json"
DEFAULTS_PATH = ROOT / "config" / "score_defaults.yaml"


@dataclass(frozen=True)
class Pack:
    pack_id: str
    spec: dict[str, Any]
    sha256: str
    path: Path

    @property
    def weights(self) -> dict[str, float]:
        return self.spec["score"]["weights"]

    @property
    def gate(self) -> dict[str, float]:
        return self.spec["score"]["gate"]


def load_defaults() -> dict[str, Any]:
    return yaml.safe_load(DEFAULTS_PATH.read_text())


def _apply_defaults(spec: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    score = dict(spec.get("score") or {})
    score["weights"] = {**defaults["weights"], **(score.get("weights") or {})}
    score["gate"] = {**defaults["gate"], **(score.get("gate") or {})}
    score.setdefault("reach_source_denominator", defaults["reach_source_denominator"])
    spec = dict(spec)
    spec["score"] = score
    spec.setdefault("cadence_default", "nightly")
    return spec


def validate(spec: dict[str, Any]) -> list[str]:
    """Return a list of problems; empty means valid."""
    schema = json.loads(SCHEMA_PATH.read_text())
    validator = jsonschema.Draft202012Validator(schema)
    problems = [f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}" for e in validator.iter_errors(spec)]
    w = spec.get("score", {}).get("weights", {})
    if w and abs(sum(w.values()) - 1.0) > 0.001:
        problems.append(f"score/weights: sum is {sum(w.values()):.3f}, must be 1.000")
    persona_ids = [p["id"] for p in spec.get("personas", [])]
    if len(persona_ids) != len(set(persona_ids)):
        problems.append("personas: duplicate persona id")
    canon = [p["canonical"] for p in spec.get("products", [])]
    if len(canon) != len(set(canon)):
        problems.append("products: duplicate canonical name")
    parent = spec.get("parent_pack_id")
    if parent and parent == spec.get("pack_id"):
        problems.append("parent_pack_id: a pack cannot be its own parent")
    return problems


def load_pack(path: Path, defaults: dict[str, Any] | None = None) -> Pack:
    raw = path.read_bytes()
    spec = yaml.safe_load(raw)
    if not isinstance(spec, dict):
        raise ValueError(f"{path}: not a mapping")
    spec = _apply_defaults(spec, defaults or load_defaults())
    problems = validate(spec)
    if problems:
        raise ValueError(f"{path.name}: invalid pack\n  - " + "\n  - ".join(problems))
    return Pack(pack_id=spec["pack_id"], spec=spec, sha256=hashlib.sha256(raw).hexdigest(), path=path)


def load_all(packs_dir: Path = PACKS_DIR) -> list[Pack]:
    defaults = load_defaults()
    packs = [load_pack(p, defaults) for p in sorted(packs_dir.glob("*.yaml")) if not p.name.startswith("_")]
    ids = {p.pack_id for p in packs}
    for p in packs:
        parent = p.spec.get("parent_pack_id")
        if parent and parent not in ids:
            raise ValueError(f"{p.pack_id}: parent_pack_id {parent!r} is not a pack in {packs_dir}")
    # parents before children so the FK resolves
    return sorted(packs, key=lambda p: (p.spec.get("parent_pack_id") is not None, p.pack_id))


# ---------------------------------------------------------------------------
# Postgres upsert
# ---------------------------------------------------------------------------
_UPSERT_PACK = """
INSERT INTO q2d.pack (pack_id, name, version, status, parent_pack_id, cadence_default, boundary,
  industry_id, subindustry_ids, naics, keywords_seed, keywords_exclude, author_max_followers,
  ontology, outcome_signals, expected_themes,
  w_frequency, w_velocity, w_intensity, w_wtp, w_solution_gap, w_reach,
  gate_min_records, gate_min_sources, gate_min_personas, gate_min_wtp, gate_max_source_share,
  reach_source_denominator, spec, spec_sha256)
VALUES (%(pack_id)s, %(name)s, %(version)s, %(status)s, %(parent_pack_id)s, %(cadence_default)s, %(boundary)s,
  %(industry_id)s, %(subindustry_ids)s, %(naics)s, %(keywords_seed)s, %(keywords_exclude)s, %(author_max_followers)s,
  %(ontology)s, %(outcome_signals)s, %(expected_themes)s,
  %(w_frequency)s, %(w_velocity)s, %(w_intensity)s, %(w_wtp)s, %(w_solution_gap)s, %(w_reach)s,
  %(gate_min_records)s, %(gate_min_sources)s, %(gate_min_personas)s, %(gate_min_wtp)s, %(gate_max_source_share)s,
  %(reach_source_denominator)s, %(spec)s, %(spec_sha256)s)
ON CONFLICT (pack_id) DO UPDATE SET
  name = EXCLUDED.name, version = EXCLUDED.version, status = EXCLUDED.status,
  parent_pack_id = EXCLUDED.parent_pack_id, cadence_default = EXCLUDED.cadence_default, boundary = EXCLUDED.boundary,
  industry_id = EXCLUDED.industry_id, subindustry_ids = EXCLUDED.subindustry_ids, naics = EXCLUDED.naics,
  keywords_seed = EXCLUDED.keywords_seed, keywords_exclude = EXCLUDED.keywords_exclude,
  author_max_followers = EXCLUDED.author_max_followers, ontology = EXCLUDED.ontology,
  outcome_signals = EXCLUDED.outcome_signals, expected_themes = EXCLUDED.expected_themes,
  w_frequency = EXCLUDED.w_frequency, w_velocity = EXCLUDED.w_velocity, w_intensity = EXCLUDED.w_intensity,
  w_wtp = EXCLUDED.w_wtp, w_solution_gap = EXCLUDED.w_solution_gap, w_reach = EXCLUDED.w_reach,
  gate_min_records = EXCLUDED.gate_min_records, gate_min_sources = EXCLUDED.gate_min_sources,
  gate_min_personas = EXCLUDED.gate_min_personas, gate_min_wtp = EXCLUDED.gate_min_wtp,
  gate_max_source_share = EXCLUDED.gate_max_source_share,
  reach_source_denominator = EXCLUDED.reach_source_denominator, spec = EXCLUDED.spec, spec_sha256 = EXCLUDED.spec_sha256
"""


def _many(conn, sql: str, rows) -> None:
    rows = list(rows)
    if rows:
        with conn.cursor() as cur:
            cur.executemany(sql, rows)


def upsert(conn, pack: Pack) -> None:
    s = pack.spec
    w, g = s["score"]["weights"], s["score"]["gate"]
    kw = s["keywords"]
    conn.execute(
        _UPSERT_PACK,
        {
            "pack_id": pack.pack_id, "name": s["name"], "version": s["version"], "status": s["status"],
            "parent_pack_id": s.get("parent_pack_id"), "cadence_default": s["cadence_default"],
            "boundary": s.get("boundary"),
            "industry_id": s["taxonomy"]["industry_id"], "subindustry_ids": s["taxonomy"]["subindustry_ids"],
            "naics": s["taxonomy"].get("naics", []),
            "keywords_seed": kw["seed"], "keywords_exclude": kw.get("exclude", []),
            "author_max_followers": (kw.get("author_exclusions") or {}).get("max_followers"),
            "ontology": s.get("ontology", []), "outcome_signals": s["outcome_signals"],
            "expected_themes": s.get("expected_themes", []),
            "w_frequency": w["frequency"], "w_velocity": w["velocity"], "w_intensity": w["intensity"],
            "w_wtp": w["wtp"], "w_solution_gap": w["solution_gap"], "w_reach": w["reach"],
            "gate_min_records": g["min_records"], "gate_min_sources": g["min_sources"],
            "gate_min_personas": g["min_personas"], "gate_min_wtp": g["min_wtp"],
            "gate_max_source_share": g["max_source_share"],
            "reach_source_denominator": s["score"]["reach_source_denominator"],
            "spec": json.dumps(s), "spec_sha256": pack.sha256,
        },
    )
    # child tables: replace wholesale so a removed source/product/persona disappears
    conn.execute("DELETE FROM q2d.pack_source WHERE pack_id = %s", (pack.pack_id,))
    conn.execute("DELETE FROM q2d.pack_product WHERE pack_id = %s", (pack.pack_id,))
    conn.execute("DELETE FROM q2d.pack_feature WHERE pack_id = %s", (pack.pack_id,))
    _many(conn, 
        "INSERT INTO q2d.pack_source (pack_id, source, targets, cadence, record_cap_per_run, notes) VALUES (%s,%s,%s,%s,%s,%s)",
        [(pack.pack_id, x["source"], x["targets"], x["cadence"], x.get("record_cap_per_run", 200), x.get("notes")) for x in s["sources"]],
    )
    _many(conn, 
        "INSERT INTO q2d.pack_product (pack_id, canonical, aliases, vendor, own) VALUES (%s,%s,%s,%s,%s)",
        [(pack.pack_id, x["canonical"], x.get("aliases", []), x.get("vendor"), x.get("own", False)) for x in s["products"]],
    )
    _many(conn, 
        "INSERT INTO q2d.pack_feature (pack_id, canonical, synonyms) VALUES (%s,%s,%s)",
        [(pack.pack_id, x["canonical"], x.get("synonyms", [])) for x in s["feature_glossary"]],
    )
    # personas are referenced by voice_record; upsert rather than delete so records keep their FK
    _many(conn, 
        """INSERT INTO q2d.pack_persona (pack_id, persona_id, description, markers) VALUES (%s,%s,%s,%s)
           ON CONFLICT (pack_id, persona_id) DO UPDATE SET description = EXCLUDED.description, markers = EXCLUDED.markers""",
        [(pack.pack_id, x["id"], x["description"], x.get("markers", [])) for x in s["personas"]],
    )


def sync(conn, packs_dir: Path = PACKS_DIR) -> list[str]:
    packs = load_all(packs_dir)
    for p in packs:
        upsert(conn, p)
    conn.commit()
    return [p.pack_id for p in packs]
