# Keeping the diagnostic engine current

AI/ML moves monthly. This file is the playbook for a quarterly (or event-driven)
refresh so the quiz, scoring, curriculum, and study chat never drift into a
stale worldview. Budget ~30-45 minutes.

## What goes stale, and where it lives

| Fast-moving thing | File to edit | Notes |
|---|---|---|
| Model families / IDs the app calls | `app/knowledge_base.py` → `MODELS` | One dict. The app imports from here. |
| Frontier / agentic landscape | `app/knowledge_base.py` → `FRONTIER_LANDSCAPE` | Injected into every curriculum call. |
| Local-inference hardware | `app/knowledge_base.py` → `HARDWARE_LANDSCAPE` | DGX tiers, serving stacks, quantization. |
| Compliance deadlines/frameworks | `app/knowledge_base.py` → `COMPLIANCE_LANDSCAPE` | EU AI Act dates shift — verify primaries. |
| User's own project status | `app/context.py` → `PROJECT_SNAPSHOT` | Versions, metrics, fundraise, pilots. |
| Quiz questions | `data/questions.yaml` | Keep concept-durable; bump `last_updated`. |
| Curated resources | `app/resources.py` | Verify links still resolve. |

After editing `knowledge_base.py`, bump `KNOWLEDGE_AS_OF`. After editing
`context.py`, bump `PROJECT_SNAPSHOT_AS_OF`. After editing questions, bump
`last_updated` in `questions.yaml`. The engine shows these dates to Claude and
tells it to prefer its own newer knowledge / web search when they look old, so
being a little behind degrades gracefully instead of asserting stale facts.

## Refresh procedure

1. **Re-run the research prompts** below (in a fresh Claude session with web
   search, or by hand). Each returns a dated, cited briefing.
2. **Update `app/knowledge_base.py`** sections from the briefings. Keep
   high-confidence facts; generalize or drop low-confidence benchmark claims.
3. **Confirm `MODELS`** are current, non-retired model IDs.
4. **Skim `data/questions.yaml`** — retire anything that pins a stale
   version/metric; add 1-2 questions for genuinely new concepts.
5. **Confirm `app/context.py` `PROJECT_SNAPSHOT`** with the user.
6. **Spot-check `app/resources.py`** links.
7. Bump the three "as of" dates. Commit.

## Research prompts (paste into a web-search-enabled session)

**Frontier / agentic:**
> Research the current state of frontier AI and agentic AI as of <MONTH YEAR>.
> Cover: current frontier model families (Anthropic/OpenAI/Google/open-weight);
> whether reasoning is a separate tier or a per-request toggle; MCP spec version
> and extensions; A2A and agent-memory standards; dominant agent frameworks and
> multi-agent patterns; shifts in RAG, fine-tuning, and evaluation. Verify load-
> bearing facts against primary sources and flag anything resting on SEO blogs.

**Hardware:**
> Research AI compute hardware as of <MONTH YEAR> for on-prem/local LLM
> inference at a small company. Cover: current NVIDIA local-AI desktop tiers
> (DGX Spark / DGX Station) and the best single workstation GPU; the current
> datacenter GPU generation; current same-class open-weight 70B model; shifts in
> serving stacks (vLLM/SGLang/TensorRT-LLM/Ollama) and quantization. Cite sources.

**Compliance / governance:**
> Research AI compliance and governance as of <MONTH YEAR> for a US AI startup
> selling into enterprise/industrial customers (incl. the EU). Cover: EU AI Act
> enforcement status and which provisions are in force (GPAI, Art. 50, high-risk
> timeline); US federal/state status; ISO/IEC 42001 vs NIST AI RMF vs SOC 2;
> essential governance competencies. Verify EU dates against EUR-Lex / the
> European Commission and flag anything still pending.
