"""
User context injected into every Claude curriculum, quiz, and chat call.

────────────────────────────────────────────────────────────────────────
HOW TO KEEP THIS CURRENT
────────────────────────────────────────────────────────────────────────
This file separates DURABLE facts (role, company, learning goals, working
constraints — rarely change) from VOLATILE facts (project versions, metrics,
fundraise stage, active pilots — change often).

When your projects move on:
  1. Update PROJECT_SNAPSHOT below.
  2. Bump PROJECT_SNAPSHOT_AS_OF to today's date.
That's the only edit needed — USER_CONTEXT is composed automatically, and the
"as of" date is shown to Claude so stale specifics are never presented as
current fact.
────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import datetime

# Date the volatile project facts below were last confirmed accurate.
# Bump this whenever you edit PROJECT_SNAPSHOT.
PROJECT_SNAPSHOT_AS_OF = "2026-04"

# ── DURABLE: identity, goals, working style (rarely changes) ──────────────
DURABLE_PROFILE = """\
User: Levi Webster, Founder & CEO of Quick2Labs (parent of Quick2Sell + Quick2AI).
Also Digital Business Development Manager at Siemens Smart Infrastructure.

Goal: Become an innovator in agentic AI, not just a practitioner. Deep focus on
multi-agent systems, memory architectures, tool use, and production agent evaluation.

Constraints: ADHD + prior TBI — max ~25-30 min focused sessions. Content must
chunk into short, high-density modules. No fluff. Bottom-line-first delivery."""

# ── VOLATILE: project specifics (confirm/refresh regularly) ───────────────
# These are a point-in-time snapshot. Keep PROJECT_SNAPSHOT_AS_OF in sync.
PROJECT_SNAPSHOT = """\
Active projects and systems:
- SAM classifier (sales/CD&E classification) — productionizing behind a FastAPI
  wrapper + container for on-prem/edge inference
- ADAM orchestrator (Chief of Staff agent routing to specialist agents:
  SAM/DOM/ACE/ATLAS)
- Hybrid LLM routing: frontier hosted model for hard queries + a self-hosted
  open-weight model on local hardware for the bulk of traffic
- Fundraise in progress
- JDC Power Systems pilot (CD&E automation)
- Siemens Quick2Sell sales-rep rollout (sponsor: Paul Hayes)"""


def _currency_note() -> str:
    today = datetime.date.today().isoformat()
    return (
        f"[Context currency] Durable profile is stable. Project specifics are a "
        f"snapshot as of {PROJECT_SNAPSHOT_AS_OF}; today is {today}. If a project "
        f"detail (version, metric, fundraise stage, pilot status) is older than a "
        f"few months, treat it as possibly outdated — reason about the current "
        f"state and prefer durable concepts over pinned version numbers."
    )


def build_user_context() -> str:
    return f"{DURABLE_PROFILE}\n\n{PROJECT_SNAPSHOT}\n\n{_currency_note()}"


# Composed at import time for backwards compatibility with existing imports.
USER_CONTEXT = build_user_context()
