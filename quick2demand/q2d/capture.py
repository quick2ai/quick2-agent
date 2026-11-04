"""Manual capture (Phase 0): one pack, up to N records, through the provider, into voice_record.

Plan: for each pack source (nightly and weekly alike in manual mode), discover URLs with SERP
queries built from the pack's targets and seed keywords, then pull content: a pre-built
dataset where one is configured, otherwise the page as markdown. Records land with intent
NULL; enrichment through THALOS is Phase 1. Dedupe by simhash so cross-posts collapse.
Every run is a capture_run row with its cost, and the spend guard runs before every call.
"""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from q2d.packs import ROOT, load_defaults
from q2d.providers import NormalizedPost
from q2d.providers.brightdata import BrightData, SpendGuard, SpendStop, slack_notify

PROVIDER_CFG = ROOT / "config" / "provider.yaml"

# source -> dataset key in config/provider.yaml (None: markdown fallback only)
DATASET_FOR_SOURCE = {
    "reddit": "reddit_posts", "youtube": "youtube_comments", "x": "x_posts", "linkedin": "linkedin_posts",
    "app_store": "app_store_reviews", "g2": "g2_reviews", "product_hunt": "product_hunt",
}


# ---------------------------------------------------------------------------- dedupe
_TOKEN = re.compile(r"[a-z0-9]{3,}")
NEAR_DUP_BITS = 6  # 64-bit simhash over word 3-shingles; short posts flip bits fast, so 6 not 3


def simhash(text: str, bits: int = 64) -> str:
    """64-bit simhash over word 3-shingles; near-duplicate cross-posts share most bits."""
    toks = _TOKEN.findall(text.lower())
    shingles = [" ".join(toks[i:i + 3]) for i in range(max(1, len(toks) - 2))] or [text.lower()]
    v = [0] * bits
    for sh in shingles:
        h = int.from_bytes(hashlib.blake2b(sh.encode(), digest_size=8).digest(), "big")
        for i in range(bits):
            v[i] += 1 if (h >> i) & 1 else -1
    out = 0
    for i in range(bits):
        if v[i] > 0:
            out |= 1 << i
    return f"{out:016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def author_hash(handle: str | None, pack_id: str) -> str | None:
    if not handle:
        return None
    salt = os.environ.get("Q2D_AUTHOR_SALT", "q2d-dev-salt")
    return hashlib.sha256(f"{salt}:{pack_id}:{handle.strip().lower()}".encode()).hexdigest()


# ---------------------------------------------------------------------------- plan
def plan_queries(provider: BrightData, pack_spec: dict[str, Any], sources: list[str] | None) -> list[tuple[str, str, str]]:
    """[(source, target, query)] for the pack, bounded by discovery.keywords_per_target."""
    k_per = int(provider.discovery.get("keywords_per_target", 6))
    seed = [k for k in pack_spec["keywords"]["seed"]][:k_per]
    out = []
    for src in pack_spec["sources"]:
        if sources and src["source"] not in sources:
            continue
        if src["source"] == "events":
            continue  # event weeks only
        for target in src["targets"]:
            for kw in seed:
                out.append((src["source"], target, provider.query_for(src["source"], target, kw)))
    return out


def _host(u: str) -> str:
    return urlparse(u).netloc.lower().removeprefix("www.")


# ---------------------------------------------------------------------------- run
def run_manual(conn, pack_id: str, max_records: int = 500, sources: list[str] | None = None, dry_run: bool = False) -> dict[str, Any]:
    pack = conn.execute("SELECT spec FROM q2d.pack WHERE pack_id = %s", (pack_id,)).fetchone()
    if not pack:
        raise SystemExit(f"pack {pack_id!r} is not in the database; run `q2d packs sync`")
    spec = pack[0]
    caps = {r[0]: r[1] for r in conn.execute("SELECT source::text, record_cap_per_run FROM q2d.pack_source WHERE pack_id = %s", (pack_id,))}
    cfg = yaml.safe_load(PROVIDER_CFG.read_text())
    spend_cfg = load_defaults()["spend"]
    mtd = conn.execute(
        "SELECT coalesce(sum(cost_usd),0) FROM q2d.capture_run WHERE started_at >= date_trunc('month', now())"
    ).fetchone()[0]
    guard = SpendGuard(float(mtd), spend_cfg["alert_usd"], spend_cfg["monthly_cap_usd"], on_alert=slack_notify)
    provider = BrightData(cfg, guard, dry_run=dry_run)

    run_id = uuid.uuid4()
    if not dry_run:
        conn.execute(
            "INSERT INTO q2d.capture_run (run_id, pack_id, mode, provider, notes) VALUES (%s, %s, 'manual', 'brightdata', %s)",
            (run_id, pack_id, f"phase0 manual capture, max {max_records}"),
        )
        conn.commit()

    existing_hashes = [r[0] for r in conn.execute("SELECT dedupe_hash FROM q2d.voice_record WHERE pack_id = %s", (pack_id,))]
    seen_urls = {r[0] for r in conn.execute("SELECT source_url FROM q2d.voice_record WHERE pack_id = %s", (pack_id,))}
    stats = {"queries": 0, "urls": 0, "fetched": 0, "new": 0, "dupes": 0, "per_source": {}, "status": "ok"}
    status = "ok"
    try:
        queries = plan_queries(provider, spec, sources)
        stats["queries"] = len(queries)
        per_source_new: dict[str, int] = {}
        for source, target, q in queries:
            if stats["new"] >= max_records:
                break
            if per_source_new.get(source, 0) >= caps.get(source, 200):
                continue
            for hit in provider.serp(q):
                if stats["new"] >= max_records or per_source_new.get(source, 0) >= caps.get(source, 200):
                    break
                url = hit.get("link")
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                stats["urls"] += 1
                posts = _pull(provider, source, target, url)
                stats["fetched"] += 1
                for post in posts:
                    h = simhash(post.text)
                    if any(hamming(h, e) <= NEAR_DUP_BITS for e in existing_hashes):
                        stats["dupes"] += 1
                        continue
                    existing_hashes.append(h)
                    if not dry_run:
                        _insert(conn, pack_id, run_id, post, h)
                    stats["new"] += 1
                    per_source_new[source] = per_source_new.get(source, 0) + 1
            if not dry_run:
                conn.commit()
        stats["per_source"] = per_source_new
    except SpendStop as e:
        status = "paused"
        stats["status"] = f"paused: {e}"
        slack_notify(f"Quick2Demand capture paused for {pack_id}: {e}")
    except Exception as e:  # noqa: BLE001 - a failed run must be recorded, then re-raised
        status = "failed"
        stats["status"] = f"failed: {e}"
        slack_notify(f"Quick2Demand capture FAILED for {pack_id}: {e}")
        raise
    finally:
        stats["cost_usd"] = round(provider.guard.run_cost, 4)
        stats["calls"] = provider.calls
        if not dry_run:
            conn.execute(
                "UPDATE q2d.capture_run SET finished_at = now(), status = %s, records_in = %s, records_new = %s, cost_usd = %s, notes = %s WHERE run_id = %s",
                (status, stats["fetched"], stats["new"], stats["cost_usd"], stats["status"], run_id),
            )
            conn.commit()
    if dry_run:
        print(f"DRY RUN · {pack_id}: {stats['queries']} SERP queries planned, projected ${stats['cost_usd']:.2f} for discovery; "
              f"content fetches are billed per URL found (not projectable before discovery).")
        for line in provider.planned[:12]:
            print("  " + line)
        if len(provider.planned) > 12:
            print(f"  ... {len(provider.planned) - 12} more")
    else:
        print(f"{pack_id}: {stats['new']} new records ({stats['dupes']} dupes) from {stats['fetched']} pages, ${stats['cost_usd']:.2f}, status {status}")
    return stats


def _pull(provider: BrightData, source: str, target: str, url: str) -> list[NormalizedPost]:
    key = DATASET_FOR_SOURCE.get(source)
    if key:
        rows = provider.dataset_scrape(key, [{"url": url}])
        posts = [p for p in (provider.normalize_dataset_row(source, target, r) for r in rows) if p]
        if posts:
            return posts
    md, cost = provider.fetch_markdown(url)
    post = provider.normalize_page(source, target if source != "forum" else _host(url), url, md, cost)
    return [post] if post else []


def _insert(conn, pack_id: str, run_id: uuid.UUID, post: NormalizedPost, dedupe: str) -> None:
    conn.execute(
        """INSERT INTO q2d.voice_record
             (pack_id, source, source_target, source_url, published_at, author_hash, text, dedupe_hash, capture_run_id, raw)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (pack_id, dedupe_hash) DO NOTHING""",
        (pack_id, post.source, post.source_target, post.source_url, post.published_at,
         author_hash(post.author_handle, pack_id), post.text, dedupe, run_id,
         __import__("json").dumps(post.raw, default=str)),
    )
