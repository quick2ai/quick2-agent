import pytest

from q2d.capture import NEAR_DUP_BITS, hamming, simhash
from q2d.providers.brightdata import SpendGuard, SpendStop, _clean_markdown, _parse_ts


def test_simhash_near_duplicates_are_close():
    a = "Our building automation vendor locks the graphics behind a dealer license and we cannot change a setpoint schedule ourselves."
    b = a.upper().replace(".", "!")                       # cross-post with case and punctuation changes
    b2 = a + " Edit: typo."                               # same post, trailing edit
    c = "Cursor silently changed the rate limits on the Ultra plan and my team hit the weekly cap by Wednesday."
    assert hamming(simhash(a), simhash(b)) <= NEAR_DUP_BITS
    assert hamming(simhash(a), simhash(b2)) <= NEAR_DUP_BITS
    assert hamming(simhash(a), simhash(c)) > 20


def test_spend_guard_alerts_once_and_stops_at_cap():
    alerts = []
    g = SpendGuard(month_to_date_usd=190, alert_usd=200, cap_usd=300, on_alert=alerts.append)
    g.reserve(5)
    assert alerts == []
    g.reserve(6)
    assert len(alerts) == 1
    g.reserve(50)
    assert len(alerts) == 1
    with pytest.raises(SpendStop):
        g.reserve(100)
    assert g.run_cost == 61


def test_markdown_cleanup_drops_links_and_images():
    md = "# Title\n\n![img](http://x/y.png) Some **bold** text [link text](http://a) and `code`.\n\n\n> quoted"
    out = _clean_markdown(md)
    assert "http://" not in out and "Title" in out and "link text" in out and "quoted" in out


def test_timestamp_parsing():
    assert _parse_ts("2026-04-17T16:51:33.828499Z").year == 2026
    assert _parse_ts("2026-04-17").month == 4
    assert _parse_ts(1760000000).year == 2025
    assert _parse_ts("") is None
