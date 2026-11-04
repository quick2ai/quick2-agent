"""Scoring tests against a real Postgres. Set Q2D_TEST_DATABASE_URL to a disposable database.
The test resets the q2d schema; never point it at the tailnet database."""
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from q2d import db, packs

URL = os.environ.get("Q2D_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Q2D_TEST_DATABASE_URL not set")


@pytest.fixture
def conn():
    c = db.connect(URL)
    c.execute("DROP SCHEMA IF EXISTS q2d CASCADE; DROP TABLE IF EXISTS public.q2d_migration")
    c.commit()
    db.migrate(c)
    packs.sync(c)
    yield c
    c.close()


def _theme(conn, pack_id, label):
    tid = conn.execute("INSERT INTO q2d.theme (pack_id, label, human_reviewed) VALUES (%s,%s,true) RETURNING theme_id", (pack_id, label)).fetchone()[0]
    return tid


def _rec(conn, pack_id, tid, *, source="reddit", target="r/x", persona, intent, pain=3, names=False, days_ago=1, text=None, outcome=None):
    text = text or f"record {uuid.uuid4()}"
    conn.execute(
        """INSERT INTO q2d.voice_record (pack_id, source, source_target, source_url, published_at, text, intent, pain_severity,
             persona, names_a_solution, dedupe_hash, theme_id, evidence_quote, outcome_claim)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (pack_id, source, target, f"https://example.com/{uuid.uuid4()}", datetime.now(timezone.utc) - timedelta(days=days_ago),
         text, intent, pain, persona, names, uuid.uuid4().hex, tid, text[:100], outcome),
    )


def test_gate_requires_all_conditions(conn):
    pk = "ai-tools-adoption"
    tid = _theme(conn, pk, "Connectors say connected then fail")
    personas = ["smb_owner", "sales_rep", "ops_manager"]
    sources = ["reddit", "hn", "g2", "forum", "news"]
    for i in range(25):
        _rec(conn, pk, tid, source=sources[i % 5], target=f"t{i % 5}", persona=personas[i % 3],
             intent="willingness_to_pay" if i < 3 else "complaint")
    conn.commit()
    row = conn.execute("SELECT record_count, source_count, persona_count, wtp_count, max_source_share, evidence_gate_passed FROM q2d.theme_score_current WHERE theme_id=%s", (tid,)).fetchone()
    assert row[0] == 25 and row[1] == 5 and row[2] == 3 and row[3] == 3
    assert row[5] is True
    # one fewer wtp record and the gate closes
    conn.execute("UPDATE q2d.voice_record SET intent='complaint' WHERE theme_id=%s AND intent='willingness_to_pay' AND ctid = (SELECT ctid FROM q2d.voice_record WHERE theme_id=%s AND intent='willingness_to_pay' LIMIT 1)", (tid, tid))
    conn.commit()
    assert conn.execute("SELECT evidence_gate_passed FROM q2d.theme_score_current WHERE theme_id=%s", (tid,)).fetchone()[0] is False


def test_single_thread_dominance_fails_gate(conn):
    pk = "ai-tools-adoption"
    tid = _theme(conn, pk, "One loud thread")
    for i in range(30):
        _rec(conn, pk, tid, source="reddit", target="r/one" if i < 20 else f"r/{i}", persona=["smb_owner", "sales_rep", "it_admin"][i % 3],
             intent="switching" if i < 5 else "complaint")
    conn.commit()
    row = conn.execute("SELECT max_source_share, evidence_gate_passed FROM q2d.theme_score_current WHERE theme_id=%s", (tid,)).fetchone()
    assert float(row[0]) > 0.6 and row[1] is False


def test_score_components_and_weights(conn):
    pk = "building-automation-energy"
    t_hot = _theme(conn, pk, "Licensing lock-in")
    t_cold = _theme(conn, pk, "Nice graphics")
    for i in range(10):
        _rec(conn, pk, t_hot, persona=["controls_technician", "facility_manager", "energy_manager"][i % 3],
             intent="switching" if i < 5 else "complaint", pain=5, names=False, source=["reddit", "forum", "news", "g2"][i % 4], target=f"s{i%4}")
    for i in range(10):
        _rec(conn, pk, t_cold, persona="facility_manager", intent="praise", pain=0, names=True, source="reddit", target="r/one")
    conn.commit()
    rows = {r[0]: r for r in conn.execute(
        "SELECT label, frequency_n, intensity_n, wtp_n, solution_gap_n, reach_n, opportunity_score, w_intensity, w_wtp FROM q2d.theme_score_current").fetchall()}
    hot, cold = rows["Licensing lock-in"], rows["Nice graphics"]
    assert float(hot[1]) == 1.0 and float(cold[1]) == 1.0          # same 90d count -> both at pack max
    assert float(hot[2]) == 1.0 and float(cold[2]) == 0.0          # pain 5/5 vs praise-only (no qualifying intents)
    assert float(hot[3]) == 0.5 and float(cold[3]) == 0.0          # 5 of 10 switching
    assert float(hot[4]) == 1.0 and float(cold[4]) == 0.0          # nobody names a solution vs everybody does
    assert float(hot[5]) > float(cold[5])                          # 4 sources x 3 personas vs 1 x 1
    assert float(hot[6]) > float(cold[6])
    # building automation weights: intensity and wtp 0.25 each
    assert float(hot[7]) == 0.25 and float(hot[8]) == 0.25
    expected = 100 * (0.10 * 1 + 0.10 * 0 + 0.25 * 1 + 0.25 * 0.5 + 0.15 * 1 + 0.15 * float(hot[5]))
    assert abs(float(hot[6]) - round(expected, 1)) < 0.11


def test_status_emerging_rising_and_history_snapshot(conn):
    pk = "dev-tooling"
    t_new = _theme(conn, pk, "Brand new")
    t_rise = _theme(conn, pk, "Rising")
    _rec(conn, pk, t_new, persona="solo_developer", intent="complaint", days_ago=2)
    # rising: 14 mentions in the last 7 days vs 8 in the prior 28 -> ratio (2/day)/(0.29/day) = 7 > 1.5
    for d in range(14):
        _rec(conn, pk, t_rise, persona="solo_developer", intent="complaint", days_ago=(d % 7) + 0)
    for d in range(8):
        _rec(conn, pk, t_rise, persona="indie_hacker", intent="complaint", days_ago=10 + d * 3)
    conn.commit()
    st = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT label, status::text, velocity_ratio FROM q2d.theme_score_current").fetchall()}
    assert st["Brand new"][0] == "emerging"
    # 'Rising' was also first seen inside 30 days, so emerging wins; force first_seen older and re-check
    conn.execute("UPDATE q2d.voice_record SET published_at = published_at - interval '60 days' WHERE theme_id=%s AND persona='indie_hacker' AND ctid = (SELECT ctid FROM q2d.voice_record WHERE theme_id=%s AND persona='indie_hacker' LIMIT 1)", (t_rise, t_rise))
    conn.commit()
    st = {r[0]: (r[1], float(r[2]) if r[2] is not None else None) for r in conn.execute("SELECT label, status::text, velocity_ratio FROM q2d.theme_score_current").fetchall()}
    assert st["Rising"][0] == "rising" and st["Rising"][1] > 1.5
    n = conn.execute("SELECT q2d.snapshot_theme_scores()").fetchone()[0]
    conn.commit()
    assert n == 2
    assert conn.execute("SELECT count(*) FROM q2d.theme_score_history").fetchone()[0] == 2


def test_dashboard_view_hides_pii_quotes_and_unreviewed_themes(conn):
    pk = "ai-tools-adoption"
    tid = _theme(conn, pk, "Reviewed")
    _rec(conn, pk, tid, persona="smb_owner", intent="complaint", text="public quote")
    conn.execute("INSERT INTO q2d.voice_record (pack_id, source, source_url, text, dedupe_hash, theme_id, persona, intent, evidence_quote, pii_flag) VALUES (%s,'reddit','https://e.com/p','private thing','h1',%s,'smb_owner','complaint','PRIVATE',true)", (pk, tid))
    hidden = conn.execute("INSERT INTO q2d.theme (pack_id, label, human_reviewed) VALUES (%s,'Unreviewed',false) RETURNING theme_id", (pk,)).fetchone()[0]
    _rec(conn, pk, hidden, persona="smb_owner", intent="complaint")
    conn.commit()
    rows = conn.execute("SELECT label, top_quotes FROM q2d.dashboard_theme").fetchall()
    assert [r[0] for r in rows] == ["Reviewed"]
    assert all(q["quote"] != "PRIVATE" for q in rows[0][1])
