import copy

import pytest

from q2d import packs


def test_all_shipped_packs_validate():
    loaded = packs.load_all()
    assert {p.pack_id for p in loaded} == {"ai-tools-adoption", "dev-tooling", "building-automation-energy"}
    for p in loaded:
        assert abs(sum(p.weights.values()) - 1) < 1e-6
        assert p.gate["min_records"] >= 1


def test_parent_sorts_before_child():
    ids = [p.pack_id for p in packs.load_all()]
    assert ids.index("ai-tools-adoption") < ids.index("dev-tooling")


def test_building_automation_shifts_weight_to_intensity_and_wtp():
    ba = next(p for p in packs.load_all() if p.pack_id == "building-automation-energy")
    ai = next(p for p in packs.load_all() if p.pack_id == "ai-tools-adoption")
    assert ba.weights["intensity"] > ai.weights["intensity"]
    assert ba.weights["wtp"] > ai.weights["wtp"]
    assert ba.gate["min_records"] == 15 and ai.gate["min_records"] == 25


def test_weights_must_sum_to_one():
    spec = copy.deepcopy(next(p for p in packs.load_all() if p.pack_id == "ai-tools-adoption").spec)
    spec["score"]["weights"]["frequency"] = 0.5
    assert any("sum is" in p for p in packs.validate(spec))


def test_duplicate_persona_rejected():
    spec = copy.deepcopy(next(p for p in packs.load_all() if p.pack_id == "ai-tools-adoption").spec)
    spec["personas"].append(dict(spec["personas"][0]))
    assert any("duplicate persona" in p for p in packs.validate(spec))


def test_defaults_fill_missing_score_block(tmp_path):
    minimal = packs.load_all()[0].spec | {"pack_id": "x-minimal", "parent_pack_id": None}
    minimal = {k: v for k, v in minimal.items() if k != "parent_pack_id"}
    minimal.pop("score")
    p = tmp_path / "x-minimal.yaml"
    import yaml
    p.write_text(yaml.safe_dump(minimal))
    loaded = packs.load_pack(p)
    assert loaded.weights == packs.load_defaults()["weights"]
    assert loaded.gate == packs.load_defaults()["gate"]


def test_unknown_field_rejected():
    spec = copy.deepcopy(packs.load_all()[0].spec)
    spec["surprise"] = 1
    assert any("surprise" in p for p in packs.validate(spec))
