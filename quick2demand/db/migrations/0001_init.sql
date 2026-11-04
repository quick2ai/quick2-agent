-- Quick2Demand · Phase 0 · schema v0.1
-- Postgres 16+. pgvector is used when present; the embedding column is added only if the
-- extension is available so this migration runs on a dev box without it.
-- Records never leave the tailnet. Notion receives themes and quotes only.

BEGIN;

CREATE SCHEMA IF NOT EXISTS q2d;
SET search_path = q2d, public;

-- ---------------------------------------------------------------------------
-- Enums (closed sets from the PRD data model)
-- ---------------------------------------------------------------------------
DO $$ BEGIN
  CREATE TYPE q2d.source_kind AS ENUM
    ('reddit','x','hn','g2','capterra','app_store','youtube','forum','news','linkedin','product_hunt','github','events');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE q2d.intent_kind AS ENUM
    ('complaint','praise','feature_request','switching','willingness_to_pay','workaround','question','comparison');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE q2d.company_size_kind AS ENUM ('solo','smb','mid','enterprise','unknown');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE q2d.theme_status_kind AS ENUM ('emerging','rising','stable','declining');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE q2d.decision_kind AS ENUM ('watch','validate','build','kill');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE q2d.pack_status_kind AS ENUM ('draft','seeded','active','paused');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE q2d.cadence_kind AS ENUM ('nightly','weekly','event_weeks');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- ---------------------------------------------------------------------------
-- Pack: the unit of configuration, onboarding, and sale. Loaded from packs/*.yaml.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS q2d.pack (
  pack_id                  text PRIMARY KEY CHECK (pack_id ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
  name                     text NOT NULL,
  version                  text NOT NULL,
  status                   q2d.pack_status_kind NOT NULL DEFAULT 'draft',
  parent_pack_id           text REFERENCES q2d.pack(pack_id),
  cadence_default          q2d.cadence_kind NOT NULL DEFAULT 'nightly',
  boundary                 text,
  industry_id              text NOT NULL,
  subindustry_ids          text[] NOT NULL,
  naics                    text[] NOT NULL DEFAULT '{}',
  keywords_seed            text[] NOT NULL,
  keywords_exclude         text[] NOT NULL DEFAULT '{}',
  author_max_followers     integer,
  ontology                 text[] NOT NULL DEFAULT '{}',
  outcome_signals          text[] NOT NULL,
  expected_themes          text[] NOT NULL DEFAULT '{}',
  -- Opportunity Score weights (sum to 1) and evidence gate, per-pack overrides of config/score_defaults.yaml
  w_frequency              numeric(4,3) NOT NULL,
  w_velocity               numeric(4,3) NOT NULL,
  w_intensity              numeric(4,3) NOT NULL,
  w_wtp                    numeric(4,3) NOT NULL,
  w_solution_gap           numeric(4,3) NOT NULL,
  w_reach                  numeric(4,3) NOT NULL,
  gate_min_records         integer NOT NULL,
  gate_min_sources         integer NOT NULL,
  gate_min_personas        integer NOT NULL,
  gate_min_wtp             integer NOT NULL,
  gate_max_source_share    numeric(4,3) NOT NULL,
  reach_source_denominator integer NOT NULL DEFAULT 9,
  spec                     jsonb NOT NULL,            -- the full YAML, for provenance
  spec_sha256              text NOT NULL,
  created_at               timestamptz NOT NULL DEFAULT now(),
  updated_at               timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pack_weights_sum_to_one
    CHECK (abs((w_frequency + w_velocity + w_intensity + w_wtp + w_solution_gap + w_reach) - 1) < 0.001),
  CONSTRAINT pack_gate_share CHECK (gate_max_source_share > 0 AND gate_max_source_share <= 1)
);

CREATE TABLE IF NOT EXISTS q2d.pack_source (
  pack_id            text NOT NULL REFERENCES q2d.pack(pack_id) ON DELETE CASCADE,
  source             q2d.source_kind NOT NULL,
  targets            text[] NOT NULL,
  cadence            q2d.cadence_kind NOT NULL,
  record_cap_per_run integer NOT NULL DEFAULT 200,
  notes              text,
  PRIMARY KEY (pack_id, source)
);

CREATE TABLE IF NOT EXISTS q2d.pack_product (
  pack_id   text NOT NULL REFERENCES q2d.pack(pack_id) ON DELETE CASCADE,
  canonical text NOT NULL,
  aliases   text[] NOT NULL DEFAULT '{}',
  vendor    text,
  own       boolean NOT NULL DEFAULT false,
  PRIMARY KEY (pack_id, canonical)
);

CREATE TABLE IF NOT EXISTS q2d.pack_feature (
  pack_id   text NOT NULL REFERENCES q2d.pack(pack_id) ON DELETE CASCADE,
  canonical text NOT NULL,
  synonyms  text[] NOT NULL DEFAULT '{}',
  PRIMARY KEY (pack_id, canonical)
);

CREATE TABLE IF NOT EXISTS q2d.pack_persona (
  pack_id     text NOT NULL REFERENCES q2d.pack(pack_id) ON DELETE CASCADE,
  persona_id  text NOT NULL CHECK (persona_id ~ '^[a-z0-9_]+$'),
  description text NOT NULL,
  markers     text[] NOT NULL DEFAULT '{}',
  PRIMARY KEY (pack_id, persona_id)
);

-- ---------------------------------------------------------------------------
-- Theme: one per clustered need. Editorial and decision fields live here;
-- counts and scores are computed by the views in 0002 and snapshotted nightly.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS q2d.theme (
  theme_id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  pack_id              text NOT NULL REFERENCES q2d.pack(pack_id),
  label                text NOT NULL,
  description          text,
  jtbd_statement       text,                 -- "When I..., I want..., so I can..."
  human_reviewed       boolean NOT NULL DEFAULT false,  -- 10-minute review before dashboard
  decision             q2d.decision_kind,
  decided_at           timestamptz,
  top_quotes           jsonb NOT NULL DEFAULT '[]'::jsonb,  -- [{record_id, quote, source_url}] x5
  competitor_coverage  jsonb NOT NULL DEFAULT '{}'::jsonb,  -- {product: solves|partial|none}
  created_at           timestamptz NOT NULL DEFAULT now(),
  updated_at           timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT theme_decision_dated CHECK ((decision IS NULL) = (decided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS theme_pack_idx ON q2d.theme(pack_id);

-- ---------------------------------------------------------------------------
-- Voice Record: one per captured post. Raw handles are never stored.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS q2d.voice_record (
  record_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  pack_id            text NOT NULL REFERENCES q2d.pack(pack_id),
  subindustry_id     text,
  source             q2d.source_kind NOT NULL,
  source_target      text,                              -- subreddit, forum, channel, category
  source_url         text NOT NULL,                     -- provenance; required for every record
  published_at       timestamptz,
  captured_at        timestamptz NOT NULL DEFAULT now(),
  author_hash        text,                              -- sha256 of handle + pack salt; never the handle
  text               text NOT NULL CHECK (length(text) <= 4000),
  products           text[] NOT NULL DEFAULT '{}',      -- normalized against pack_product
  features           text[] NOT NULL DEFAULT '{}',      -- normalized against pack_feature
  intent             q2d.intent_kind,
  sentiment          real CHECK (sentiment BETWEEN -1 AND 1),
  pain_severity      smallint CHECK (pain_severity BETWEEN 0 AND 5),
  outcome_claim      jsonb,                             -- {metric, value, direction}
  persona            text,
  company_size_hint  q2d.company_size_kind NOT NULL DEFAULT 'unknown',
  evidence_quote     text CHECK (evidence_quote IS NULL OR length(evidence_quote) <= 300),
  names_a_solution   boolean NOT NULL DEFAULT false,    -- names a product as solving the need
  confidence         real CHECK (confidence BETWEEN 0 AND 1),
  model_used         text,                              -- local model id or 'claude'; set by THALOS routing
  second_pass        boolean NOT NULL DEFAULT false,    -- true when Claude re-ran a low-confidence local result
  theme_id           uuid REFERENCES q2d.theme(theme_id) ON DELETE SET NULL,
  dedupe_hash        text NOT NULL,                     -- simhash of text; cross-posts collapse
  pii_flag           boolean NOT NULL DEFAULT false,    -- true: quote is never surfaced
  capture_run_id     uuid,
  raw                jsonb,                             -- provider payload, kept 180 days then nulled
  CONSTRAINT voice_record_dedupe UNIQUE (pack_id, dedupe_hash),
  CONSTRAINT voice_record_url_scheme CHECK (source_url ~ '^https?://'),
  CONSTRAINT voice_record_persona_fk FOREIGN KEY (pack_id, persona)
    REFERENCES q2d.pack_persona(pack_id, persona_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS voice_record_pack_published_idx ON q2d.voice_record(pack_id, published_at DESC);
CREATE INDEX IF NOT EXISTS voice_record_theme_idx ON q2d.voice_record(theme_id);
CREATE INDEX IF NOT EXISTS voice_record_intent_idx ON q2d.voice_record(pack_id, intent);
CREATE INDEX IF NOT EXISTS voice_record_captured_idx ON q2d.voice_record(captured_at);

-- Embedding column only where pgvector exists (production has it; a bare dev box may not).
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'vector') THEN
    EXECUTE 'CREATE EXTENSION IF NOT EXISTS vector';
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_schema = 'q2d' AND table_name = 'voice_record' AND column_name = 'embedding') THEN
      EXECUTE 'ALTER TABLE q2d.voice_record ADD COLUMN embedding vector(1024)';
      EXECUTE 'CREATE INDEX voice_record_embedding_idx ON q2d.voice_record USING hnsw (embedding vector_cosine_ops)';
    END IF;
  ELSE
    RAISE NOTICE 'pgvector not available: voice_record.embedding skipped; rerun this migration once the extension is installed';
  END IF;
END $$;

-- ---------------------------------------------------------------------------
-- Opportunity: one row per theme that passes the evidence gate and enters working-backwards.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS q2d.opportunity (
  theme_id          uuid PRIMARY KEY REFERENCES q2d.theme(theme_id) ON DELETE CASCADE,
  prfaq_url         text,
  jtbd              text,
  feature_spec      jsonb,     -- {user_story, acceptance_criteria[3], success_metric, smallest_slice}
  validation_test   jsonb,     -- {rung, test, pass_bar, cost, started_at}
  validation_result jsonb,     -- {passed, evidence, finished_at}
  decision          q2d.decision_kind,
  decided_at        timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Capture runs: cost and health per run. Feeds the $200 spend alert and the $300/month cap.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS q2d.capture_run (
  run_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  pack_id      text NOT NULL REFERENCES q2d.pack(pack_id),
  source       q2d.source_kind,
  provider     text NOT NULL DEFAULT 'brightdata',
  mode         text NOT NULL DEFAULT 'manual' CHECK (mode IN ('manual','nightly','weekly','event')),
  started_at   timestamptz NOT NULL DEFAULT now(),
  finished_at  timestamptz,
  status       text NOT NULL DEFAULT 'running' CHECK (status IN ('running','ok','failed','paused')),
  records_in   integer NOT NULL DEFAULT 0,
  records_new  integer NOT NULL DEFAULT 0,
  cost_usd     numeric(10,4) NOT NULL DEFAULT 0,
  notes        text
);
CREATE INDEX IF NOT EXISTS capture_run_pack_started_idx ON q2d.capture_run(pack_id, started_at DESC);

-- ---------------------------------------------------------------------------
-- Label sheet: 200 hand-labeled records per pack for the classifier quality gate.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS q2d.label (
  label_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  pack_id        text NOT NULL REFERENCES q2d.pack(pack_id),
  record_id      uuid NOT NULL REFERENCES q2d.voice_record(record_id) ON DELETE CASCADE,
  labeler        text NOT NULL,
  intent         q2d.intent_kind,
  features       text[] NOT NULL DEFAULT '{}',
  persona        text,
  pain_severity  smallint CHECK (pain_severity BETWEEN 0 AND 5),
  wtp            boolean,
  notes          text,
  labeled_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (record_id, labeler)
);

-- updated_at maintenance
CREATE OR REPLACE FUNCTION q2d.touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at = now(); RETURN NEW; END $$;

DO $$ BEGIN
  CREATE TRIGGER pack_touch BEFORE UPDATE ON q2d.pack FOR EACH ROW EXECUTE FUNCTION q2d.touch_updated_at();
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
  CREATE TRIGGER theme_touch BEFORE UPDATE ON q2d.theme FOR EACH ROW EXECUTE FUNCTION q2d.touch_updated_at();
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
  CREATE TRIGGER opportunity_touch BEFORE UPDATE ON q2d.opportunity FOR EACH ROW EXECUTE FUNCTION q2d.touch_updated_at();
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

COMMIT;
