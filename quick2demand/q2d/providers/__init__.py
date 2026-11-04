"""Data providers. One normalized output (NormalizedPost); provider knowledge stays in each adapter."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class NormalizedPost:
    """What every provider hands back. Everything downstream (dedupe, enrichment, scoring)
    reads this shape only, so a second provider or RSS can replace any source."""

    source: str                     # q2d.source_kind
    source_target: str | None       # subreddit, forum host, channel, category
    source_url: str
    text: str
    published_at: datetime | None = None
    author_handle: str | None = None  # hashed before storage; never stored raw
    raw: dict[str, Any] = field(default_factory=dict)
    provider_cost_usd: float = 0.0
