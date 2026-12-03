"""
Knowledge-currency layer — the ONE place to edit when the field moves.

────────────────────────────────────────────────────────────────────────
WHY THIS FILE EXISTS
────────────────────────────────────────────────────────────────────────
AI/ML moves fast: models, local-inference hardware, agent patterns, and
compliance deadlines all change on the order of months. The diagnostic quiz,
scoring, curriculum, and study chat all pull their "what's current" facts
from here so the engine doesn't silently teach a stale worldview.

HOW TO REFRESH (do this every ~quarter, or when something big ships):
  1. Update the dated sections below with current facts.
  2. Bump KNOWLEDGE_AS_OF to today.
  3. (Optional) Re-run the research prompts in scripts/refresh_notes.md.
Every Claude prompt is told this date and instructed to lean on its own
newer knowledge / web search when this file looks out of date — so being a
little behind degrades gracefully instead of asserting stale facts.
────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import datetime

# Last date the facts below were reviewed. Bump on every edit.
KNOWLEDGE_AS_OF = "2026-12"

# ── Current model & frontier landscape ────────────────────────────────────
# (Filled from the late-2026 research pass — see scripts/refresh_notes.md)
FRONTIER_LANDSCAPE = """\
# PLACEHOLDER — completed once the frontier/agentic briefing lands.
"""

# ── Current local / on-prem inference hardware ────────────────────────────
HARDWARE_LANDSCAPE = """\
Local / on-prem inference hardware (as of late 2026):
- NVIDIA DGX Spark is now the ENTRY tier of a two-tier desktop line: GB10
  Grace Blackwell superchip, ~128 GB unified memory, runs models up to ~100B
  params, ~$3-4.7K. Good for 70B-class quantized inference for a few users.
- NVIDIA DGX Station is the high-end on-prem box: GB300 Grace Blackwell Ultra,
  ~748 GB unified memory, trillion-param headroom; reseller-listed ~$90-100K.
- Best single workstation GPU for local serving: NVIDIA RTX PRO 6000 Blackwell
  (96 GB GDDR7); runs a 70B at FP8 with KV-cache headroom, or MoE models like
  gpt-oss 120B. Memory capacity decides what fits; memory bandwidth decides
  speed (inference is bandwidth-bound).
- Datacenter GPUs: late 2026 is the Blackwell / Blackwell Ultra -> Vera Rubin
  transition (Rubin ramping in volume Q4 2026).
- Current same-class open-weight model to Llama 3.1 70B is Llama 3.3 70B.
- Serving stacks: vLLM remains the default; SGLang risen as a serious
  production alternative; Hugging Face TGI went to maintenance mode (Mar 2026);
  llama.cpp/Ollama for simple local; TensorRT-LLM fastest on NVIDIA.
  NVFP4 (Blackwell-native 4-bit) is now a mainstream deployment path.
"""

# ── Current AI governance / compliance landscape ──────────────────────────
COMPLIANCE_LANDSCAPE = """\
AI governance & compliance (as of late 2026):
- EU AI Act (in force 1 Aug 2024, staged application):
  * Prohibited practices + AI-literacy duties: live since Feb 2025.
  * GPAI (general-purpose AI model) obligations: live since 2 Aug 2025;
    EU AI Office gained GPAI enforcement powers 2 Aug 2026. Duties: technical
    documentation, downstream info, copyright policy, training-data summary;
    systemic-risk models add evals/adversarial testing, incident reporting.
    Penalties up to 3% global turnover or EUR 15M. Legacy GPAI compliance by
    2 Aug 2027. Voluntary GPAI Code of Practice signed by major labs.
  * Art. 50 transparency (disclose AI interaction; label AI-generated content/
    deepfakes): applicable from 2 Aug 2026.
  * High-risk system obligations were DEFERRED via the "Digital Omnibus":
    Annex III standalone high-risk ~2 Dec 2027; Annex I embedded ~2 Aug 2028.
    (Omnibus formal-adoption status was still settling in late 2026 — verify.)
  * Provider vs deployer boundary matters: a customer (e.g. an industrial
    enterprise) is usually a DEPLOYER, but inherits PROVIDER duties if it
    rebrands, substantially modifies, or repurposes your system to high-risk.
- US: no comprehensive federal AI statute; patchwork of a deregulatory/
  preemption-leaning federal posture + state laws (Colorado AI Act, California
  SB 53, Texas TRAIGA) + voluntary NIST AI RMF.
- Standards to know:
  * ISO/IEC 42001:2023 — AI management system; the only certifiable one,
    increasingly a procurement gating item (like ISO 27001 for infosec).
  * NIST AI RMF (Govern/Map/Measure/Manage) — voluntary internal baseline.
  * SOC 2 — security attestation buyers routinely require (not AI-specific).
- Essential competencies: AI inventory + risk classification, risk-management
  lifecycle, model/system cards + technical docs, human oversight, logging &
  retention (EU deployer logs >= 6 months), Art. 50 labelling, a management
  system mappable to ISO 42001, and provider/deployer contract clarity.
NOTE: compliance dates shift; treat specifics older than a quarter as
provisional and verify against primary sources (EUR-Lex, NIST, state sites).
"""


def currency_briefing() -> str:
    """Dated 'what's current' briefing injected into Claude prompts."""
    today = datetime.date.today().isoformat()
    return f"""\
=== KNOWLEDGE CURRENCY (reviewed {KNOWLEDGE_AS_OF}; today is {today}) ===
Use the facts below as the current baseline. If today's date is well past the
review date, prefer your own more recent knowledge and (where available) web
search over any specific version/date/price below, and say when something may
have moved on.

{FRONTIER_LANDSCAPE}
{HARDWARE_LANDSCAPE}
{COMPLIANCE_LANDSCAPE}
=== END KNOWLEDGE CURRENCY ===
"""


def short_currency_note() -> str:
    """One-liner for lighter-weight prompts (quiz follow-ups, chat)."""
    today = datetime.date.today().isoformat()
    return (
        f"[Knowledge currency: baseline reviewed {KNOWLEDGE_AS_OF}, today is "
        f"{today}. Favor current best practices; flag anything that may have "
        f"changed since the baseline.]"
    )
