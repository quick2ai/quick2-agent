"""Bright Data adapter: SERP discovery, Web Unlocker page fetch, Web Scraper API datasets.

Endpoints are the documented REST ones (bright-data-best-practices):
  POST /request                      Web Unlocker and SERP (zone decides which)
  POST /datasets/v3/scrape           Web Scraper API, synchronous
Every billable call goes through `_billable`, which asks the SpendGuard first.
Nothing here parses vertical meaning; it returns NormalizedPost and a cost.
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from urllib.parse import quote_plus

import requests

from q2d.providers import NormalizedPost


class SpendStop(RuntimeError):
    """Raised when the monthly cap would be crossed. The run is marked paused, not failed."""


class SpendGuard:
    """Projects cost before each call; alerts at `alert_usd`, stops at `cap_usd`."""

    def __init__(self, month_to_date_usd: float, alert_usd: float, cap_usd: float,
                 on_alert: Callable[[str], None] | None = None):
        self.spent = float(month_to_date_usd)
        self.alert_usd, self.cap_usd = float(alert_usd), float(cap_usd)
        self.on_alert = on_alert or (lambda msg: None)
        self._alerted = self.spent >= self.alert_usd
        self.run_cost = 0.0

    def reserve(self, usd: float) -> None:
        if self.spent + usd > self.cap_usd:
            raise SpendStop(f"monthly cap ${self.cap_usd:.2f} would be exceeded (spent ${self.spent:.2f}, next ${usd:.4f})")
        self.spent += usd
        self.run_cost += usd
        if not self._alerted and self.spent >= self.alert_usd:
            self._alerted = True
            self.on_alert(f"Quick2Demand spend alert: ${self.spent:.2f} month to date (alert at ${self.alert_usd:.0f}, cap ${self.cap_usd:.0f})")


class BrightData:
    def __init__(self, cfg: dict[str, Any], guard: SpendGuard, session: requests.Session | None = None,
                 api_key: str | None = None, dry_run: bool = False):
        bd = cfg["brightdata"]
        self.base = bd["base_url"].rstrip("/")
        self.timeout = bd.get("request_timeout_s", 90)
        self.dataset_timeout = bd.get("dataset_timeout_s", 600)
        self.cost = bd["unit_cost_usd"]
        self.datasets = bd.get("datasets", {})
        self.discovery = bd.get("discovery", {})
        self.scaffold = cfg.get("site_scaffold", {})
        self.guard = guard
        self.dry_run = dry_run
        self.api_key = api_key or os.environ.get("BRIGHTDATA_API_KEY")
        self.unlocker_zone = os.environ.get("BRIGHTDATA_UNLOCKER_ZONE")
        self.serp_zone = os.environ.get("BRIGHTDATA_SERP_ZONE")
        self.calls = 0
        self.planned: list[str] = []
        self.s = session or requests.Session()
        if not dry_run:
            missing = [k for k, v in {"BRIGHTDATA_API_KEY": self.api_key, "BRIGHTDATA_UNLOCKER_ZONE": self.unlocker_zone,
                                      "BRIGHTDATA_SERP_ZONE": self.serp_zone}.items() if not v]
            if missing:
                raise SystemExit("Bright Data is not configured: set " + ", ".join(missing) + " (or use --dry-run)")

    # ------------------------------------------------------------------ core
    def _billable(self, kind: str, label: str, units: int = 1):
        usd = float(self.cost[kind]) * units
        self.guard.reserve(usd)
        self.calls += 1
        if self.dry_run:
            self.planned.append(f"{kind:<18} ${usd:.4f}  {label}")
        return usd

    def _post(self, path: str, payload: dict[str, Any], timeout: int | None = None) -> requests.Response:
        r = self.s.post(f"{self.base}{path}", json=payload, timeout=timeout or self.timeout,
                        headers={"Authorization": f"Bearer {self.api_key}"})
        r.raise_for_status()
        return r

    # ------------------------------------------------------------------ SERP
    def query_for(self, source: str, target: str, keyword: str) -> str:
        tpl = self.scaffold.get(source, '"{keyword}"')
        return tpl.format(target=target, keyword=keyword)

    def serp(self, query: str) -> list[dict[str, Any]]:
        """Google organic results for one query. Returns [{rank, title, link, description}]."""
        gl, hl = self.discovery.get("gl", "us"), self.discovery.get("hl", "en")
        pages = int(self.discovery.get("pages_per_query", 1))
        out: list[dict[str, Any]] = []
        for page in range(pages):
            usd = self._billable("serp_request", f"serp p{page + 1}: {query}")
            if self.dry_run:
                continue
            url = f"https://www.google.com/search?q={quote_plus(query)}&brd_json=1&gl={gl}&hl={hl}&start={page * 10}"
            data = self._post("/request", {"zone": self.serp_zone, "url": url, "format": "raw"}).json()
            for o in data.get("organic", []):
                out.append({"rank": o.get("rank"), "title": o.get("title"), "link": o.get("link"),
                            "description": o.get("description"), "cost_usd": usd / max(1, len(data.get("organic", [])))})
        return out

    # ------------------------------------------------------------------ Unlocker
    def fetch_markdown(self, url: str) -> tuple[str, float]:
        usd = self._billable("unlocker_request", f"unlocker: {url}")
        if self.dry_run:
            return "", usd
        r = self._post("/request", {"zone": self.unlocker_zone, "url": url, "format": "raw", "data_format": "markdown"})
        return r.text, usd

    # ------------------------------------------------------------------ Web Scraper API
    def dataset_scrape(self, key: str, inputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Synchronous Web Scraper API run. `key` is a name in config datasets; null id means unavailable."""
        ds = self.datasets.get(key) or {}
        if not ds.get("dataset_id"):
            return []
        usd = self._billable("dataset_record", f"dataset {key} x{len(inputs)}", units=len(inputs))
        if self.dry_run:
            return []
        r = self._post(f"/datasets/v3/scrape?dataset_id={ds['dataset_id']}&format=json",
                       inputs, timeout=self.dataset_timeout)  # type: ignore[arg-type]
        rows = r.json()
        rows = rows if isinstance(rows, list) else rows.get("data") or rows.get("results") or []
        per = usd / max(1, len(rows))
        for row in rows:
            row["_cost_usd"] = per
        return rows

    # ------------------------------------------------------------------ normalization
    @staticmethod
    def normalize_page(source: str, target: str | None, url: str, markdown: str, cost: float) -> NormalizedPost | None:
        text = _clean_markdown(markdown)
        if len(text) < 80:
            return None
        return NormalizedPost(source=source, source_target=target, source_url=url, text=text[:4000],
                              published_at=_date_from_text(markdown), raw={"kind": "page_markdown"}, provider_cost_usd=cost)

    @staticmethod
    def normalize_dataset_row(source: str, target: str | None, row: dict[str, Any]) -> NormalizedPost | None:
        """Best-effort mapping of the common Web Scraper API fields. Unknown layouts keep `raw`."""
        url = row.get("url") or row.get("post_url") or row.get("link")
        text = row.get("description") or row.get("text") or row.get("body") or row.get("content") or row.get("title") or ""
        if not url or len(text.strip()) < 20:
            return None
        ts = row.get("date_posted") or row.get("date") or row.get("timestamp") or row.get("created_at")
        return NormalizedPost(source=source, source_target=target, source_url=url, text=str(text)[:4000],
                              published_at=_parse_ts(ts), author_handle=row.get("user_posted") or row.get("author") or row.get("username"),
                              raw={k: v for k, v in row.items() if k not in ("description", "text", "body", "content")},
                              provider_cost_usd=float(row.get("_cost_usd", 0.0)))


# ---------------------------------------------------------------------- helpers
_MD_NOISE = re.compile(r"(!\[[^\]]*\]\([^)]*\))|(\[([^\]]*)\]\([^)]*\))")


def _clean_markdown(md: str) -> str:
    text = _MD_NOISE.sub(lambda m: m.group(3) or "", md or "")
    text = re.sub(r"[#>*_`|]+", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


_DATE_PATTERNS = [
    (re.compile(r"\b(20\d{2}-\d{2}-\d{2})(?:T\d{2}:\d{2}(?::\d{2})?Z?)?"), "%Y-%m-%d"),
    (re.compile(r"\b([A-Z][a-z]{2,8} \d{1,2}, 20\d{2})\b"), "%B %d, %Y"),
]


def _date_from_text(md: str) -> datetime | None:
    for rx, fmt in _DATE_PATTERNS:
        m = rx.search(md or "")
        if m:
            try:
                return datetime.strptime(m.group(1), fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None


def _parse_ts(v: Any) -> datetime | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(float(v) if float(v) < 1e12 else float(v) / 1000, tz=timezone.utc)
    s = str(v).strip().replace("Z", "+00:00")
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s, fmt)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def slack_notify(message: str) -> None:
    hook = os.environ.get("SLACK_WEBHOOK_URL")
    if not hook:
        print(f"[alert] {message}")
        return
    try:
        requests.post(hook, json={"text": message}, timeout=10)
    except requests.RequestException as e:  # never let an alert break a run
        print(f"[alert] {message} (slack failed: {e})")
