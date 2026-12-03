# AI/ML Mastery Diagnostic & Curriculum Engine

Personalized AI/ML knowledge diagnostic and 12-week learning curriculum generator for Levi Webster, Quick2Labs.

Built with FastAPI + HTMX + Tailwind + Claude API + SQLite.

## Setup (5 steps)

```bash
# 1. Clone and enter the project
cd ai-mastery

# 2. (Optional) Add your Anthropic API key
cp .env.example .env
# Edit .env and set ANTHROPIC_API_KEY=sk-ant-...
# Without a key, the app runs in mock mode with sample responses.

# 3. Run it
chmod +x run.sh
./run.sh

# 4. Open browser
# http://localhost:8000

# 5. Take the diagnostic quiz, generate your curriculum, start studying.
```

That's it. One command: `./run.sh`

## Features

- **Diagnostic Quiz:** 20 questions across 5 domains (ML Foundations, Deep Learning, LLMs/RAG, Agentic AI, Production)
- **Adaptive Follow-ups:** Claim mastery? Claude generates a harder probe to verify
- **Free-text Evaluation:** Optional written answers are evaluated by Claude and can override self-assessment
- **Weighted Scoring:** Agentic AI (35%), LLMs/RAG (25%), Deep Learning (20%), Foundations (10%), Production (10%)
- **Level Placement:** Foundations → Practitioner → Builder → Innovator
- **Knowledge Heatmap:** Bar chart + radar chart of domain scores
- **12-Week Curriculum:** Claude Opus generates a personalized roadmap tied to Quick2Labs projects
- **Study Mode:** Chat with Claude about each week's material, with streaming responses
- **Mini Assessments:** "Quiz me" button for each week generates targeted questions
- **Progress Dashboard:** Score history, level tracking, gap analysis
- **Save & Resume:** Quiz progress persisted to SQLite
- **Downloadable Curriculum:** Export as Markdown

## Stack

| Layer | Tech |
|-------|------|
| Backend | FastAPI (Python 3.11+) |
| Frontend | HTMX + Tailwind CSS (CDN) |
| LLM | Claude Opus 5.5 (scoring/curriculum) + Claude Sonnet 5.5 (chat/evaluation) |
| Database | SQLite + SQLAlchemy (async) |
| Charts | Chart.js (CDN) |

## Project Structure

```
ai-mastery/
├── app/
│   ├── main.py              # FastAPI routes
│   ├── context.py           # User context for Claude prompts
│   ├── models.py            # SQLAlchemy models + DB setup
│   ├── quiz.py              # Question loading + quiz logic
│   ├── scoring.py           # Weighted scoring + level placement
│   ├── curriculum.py        # Curriculum parsing + rendering
│   ├── claude_client.py     # Anthropic SDK wrapper + mock mode
│   ├── knowledge_base.py    # Dated "what's current" facts + model IDs
│   └── templates/           # Jinja2 + HTMX templates
├── data/
│   └── questions.yaml       # Versioned question bank (editable)
├── scripts/
│   └── refresh_notes.md     # Quarterly currency-refresh playbook
├── .env.example
├── requirements.txt
├── run.sh                   # One-command launcher
└── README.md
```

## Mock Mode

If `ANTHROPIC_API_KEY` is not set or starts with `sk-ant-your`, the app runs in mock mode:
- Curriculum generation returns a sample 12-week plan
- Follow-up questions return sample probes
- Chat returns a placeholder message
- All quiz scoring and UI features work normally

## Domains & Weights

| Domain | Weight | Questions |
|--------|--------|-----------|
| Agentic AI | 32% | 6 |
| LLMs, RAG & Fine-tuning | 22% | 4 |
| Deep Learning & Transformers | 16% | 4 |
| Governance, Safety & Compliance | 12% | 4 |
| ML Foundations | 10% | 4 |
| Production & Frontier | 8% | 4 |

Scoring is weight-driven and self-normalizing, so you can add/remove domains or
questions in `data/questions.yaml` without touching the scoring code.

## Staying current

AI/ML changes monthly, so the engine is built to be refreshed, not rewritten:

- **`app/knowledge_base.py`** — one dated source-of-truth for fast-moving facts
  (model IDs, frontier/agentic landscape, local-inference hardware, compliance
  frameworks). It's injected into every curriculum, quiz, and chat prompt, and
  it tells Claude to prefer its own newer knowledge / web search when the review
  date looks old — so being a little behind degrades gracefully.
- **`app/context.py`** — the user's own profile, split into durable facts and a
  dated project snapshot so stale versions/metrics are never asserted as current.
- **`scripts/refresh_notes.md`** — a ~30-minute quarterly playbook (with ready
  research prompts) to re-verify the landscape and bump the "as of" dates.

To refresh: run the prompts in `scripts/refresh_notes.md`, update the relevant
sections, and bump `KNOWLEDGE_AS_OF`, `PROJECT_SNAPSHOT_AS_OF`, and the
`questions.yaml` `last_updated` date. That's it — the whole engine follows.
