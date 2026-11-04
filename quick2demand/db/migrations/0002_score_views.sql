-- Quick2Demand · Phase 0 · Opportunity Score, evidence gate, status, score history
-- All components are normalized 0..1 within the pack, then weighted by the pack's weights.
-- Score = 100 * (wF*F + wV*V + wI*I + wW*W + wG*G + wR*R).

BEGIN;
SET search_path = q2d, public;

-- ---------------------------------------------------------------------------
-- Daily mention counts per theme (for velocity and spike detection)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW q2d.theme_daily AS
SELECT theme_id, pack_id, (published_at AT TIME ZONE 'UTC')::date AS day, count(*) AS mentions
FROM q2d.voice_record
WHERE theme_id IS NOT NULL AND published_at IS NOT NULL
GROUP BY theme_id, pack_id, (published_at AT TIME ZONE 'UTC')::date;

-- ---------------------------------------------------------------------------
-- Raw per-theme measures, as of now()
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION q2d.theme_measures(p_as_of timestamptz DEFAULT now())
RETURNS TABLE (
  theme_id uuid, pack_id text,
  record_count bigint, records_90d bigint, source_count bigint, persona_count bigint, wtp_count bigint,
  intensity_avg numeric, wtp_share numeric, solution_gap numeric, max_source_share numeric,
  first_seen date, last_seen date,
  mentions_7d bigint, mentions_prior_28d bigint, velocity_ratio numeric
)
LANGUAGE sql STABLE AS $$
WITH r AS (
  SELECT v.*
  FROM q2d.voice_record v
  WHERE v.theme_id IS NOT NULL
    AND v.captured_at <= p_as_of
),
base AS (
  SELECT
    r.theme_id, r.pack_id,
    count(*)                                                                  AS record_count,
    count(*) FILTER (WHERE coalesce(r.published_at, r.captured_at) >= p_as_of - interval '90 days') AS records_90d,
    count(DISTINCT r.source)                                                  AS source_count,
    count(DISTINCT r.persona)                                                 AS persona_count,
    count(*) FILTER (WHERE r.intent IN ('willingness_to_pay','switching')
                        OR r.outcome_claim IS NOT NULL)                       AS wtp_count,
    avg(r.pain_severity) FILTER (WHERE r.intent IN ('complaint','feature_request','switching','workaround'))::numeric / 5 AS intensity_avg,
    (count(*) FILTER (WHERE r.intent IN ('willingness_to_pay','switching')
                        OR r.outcome_claim IS NOT NULL))::numeric / nullif(count(*),0) AS wtp_share,
    1 - (count(*) FILTER (WHERE r.names_a_solution))::numeric / nullif(count(*),0)   AS solution_gap,
    min(coalesce(r.published_at, r.captured_at))::date                        AS first_seen,
    max(coalesce(r.published_at, r.captured_at))::date                        AS last_seen,
    count(*) FILTER (WHERE r.published_at >= p_as_of - interval '7 days')     AS mentions_7d,
    count(*) FILTER (WHERE r.published_at >= p_as_of - interval '35 days'
                       AND r.published_at <  p_as_of - interval '7 days')     AS mentions_prior_28d
  FROM r
  GROUP BY r.theme_id, r.pack_id
),
src_share AS (
  SELECT theme_id, max(cnt)::numeric / sum(cnt) AS max_source_share
  FROM (SELECT theme_id, source_target_or_source, count(*) AS cnt
        FROM (SELECT theme_id, coalesce(source_target, source::text) AS source_target_or_source FROM r) s
        GROUP BY theme_id, source_target_or_source) t
  GROUP BY theme_id
)
SELECT
  b.theme_id, b.pack_id,
  b.record_count, b.records_90d, b.source_count, b.persona_count, b.wtp_count,
  coalesce(b.intensity_avg, 0), coalesce(b.wtp_share, 0), coalesce(b.solution_gap, 1),
  coalesce(s.max_source_share, 1),
  b.first_seen, b.last_seen,
  b.mentions_7d, b.mentions_prior_28d,
  CASE WHEN b.mentions_prior_28d > 0
       THEN (b.mentions_7d::numeric / 7) / (b.mentions_prior_28d::numeric / 28)
       ELSE NULL END AS velocity_ratio
FROM base b
LEFT JOIN src_share s USING (theme_id)
$$;

-- ---------------------------------------------------------------------------
-- Score history: one row per theme per day. Decisions write back to theme; this shows
-- which signals predicted a build. Never deleted. (Declared before theme_scores reads it.)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS q2d.theme_score_history (
  theme_id             uuid NOT NULL REFERENCES q2d.theme(theme_id) ON DELETE CASCADE,
  as_of                date NOT NULL,
  record_count         bigint, source_count bigint, persona_count bigint, wtp_count bigint,
  velocity_ratio       numeric,
  frequency_n numeric, velocity_n numeric, intensity_n numeric, wtp_n numeric, solution_gap_n numeric, reach_n numeric,
  opportunity_score    numeric,
  evidence_gate_passed boolean,
  status               q2d.theme_status_kind,
  decision             q2d.decision_kind,
  PRIMARY KEY (theme_id, as_of)
);

-- ---------------------------------------------------------------------------
-- Scored themes: normalized components, weighted score, evidence gate, status
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION q2d.theme_scores(p_as_of timestamptz DEFAULT now())
RETURNS TABLE (
  theme_id uuid, pack_id text, label text,
  record_count bigint, source_count bigint, persona_count bigint, wtp_count bigint,
  intensity_avg numeric, wtp_share numeric, solution_gap numeric, max_source_share numeric,
  first_seen date, last_seen date, velocity_ratio numeric,
  frequency_n numeric, velocity_n numeric, intensity_n numeric, wtp_n numeric, solution_gap_n numeric, reach_n numeric,
  w_frequency numeric, w_velocity numeric, w_intensity numeric, w_wtp numeric, w_solution_gap numeric, w_reach numeric,
  opportunity_score numeric,
  gate_min_records integer, gate_min_sources integer, gate_min_personas integer, gate_min_wtp integer, gate_max_source_share numeric,
  evidence_gate_passed boolean,
  status q2d.theme_status_kind,
  decision q2d.decision_kind
)
LANGUAGE sql STABLE AS $$
WITH m AS (SELECT * FROM q2d.theme_measures(p_as_of)),
pk AS (
  SELECT p.*, (SELECT count(*) FROM q2d.pack_persona pp WHERE pp.pack_id = p.pack_id) AS persona_total
  FROM q2d.pack p
),
norm AS (
  SELECT
    m.*,
    (ln(1 + m.records_90d) / nullif(max(ln(1 + m.records_90d)) OVER (PARTITION BY m.pack_id), 0))::numeric AS frequency_n,
    -- LEAST ignores NULL in Postgres, so guard explicitly: no prior-28-day history means no velocity credit
    CASE WHEN m.velocity_ratio IS NULL THEN 0 ELSE least(m.velocity_ratio, 3) / 3 END             AS velocity_n,
    least(m.intensity_avg, 1)                                                                     AS intensity_n,
    least(m.wtp_share, 1)                                                                         AS wtp_n,
    least(m.solution_gap, 1)                                                                      AS solution_gap_n,
    least(( least(m.source_count::numeric / pk.reach_source_denominator, 1)
          + least(m.persona_count::numeric / nullif(pk.persona_total, 0), 1) ) / 2, 1)            AS reach_n,
    pk.w_frequency, pk.w_velocity, pk.w_intensity, pk.w_wtp, pk.w_solution_gap, pk.w_reach,
    pk.gate_min_records, pk.gate_min_sources, pk.gate_min_personas, pk.gate_min_wtp, pk.gate_max_source_share
  FROM m JOIN pk ON pk.pack_id = m.pack_id
),
prev AS (
  -- declining needs two consecutive weeks below 0.7: look at the last two weekly snapshots
  SELECT theme_id,
         bool_and(velocity_ratio < 0.7) FILTER (WHERE rn <= 2) AND count(*) FILTER (WHERE rn <= 2) = 2 AS two_weeks_declining
  FROM (SELECT theme_id, velocity_ratio, row_number() OVER (PARTITION BY theme_id ORDER BY as_of DESC) AS rn
        FROM q2d.theme_score_history
        WHERE as_of < p_as_of::date AND as_of >= (p_as_of::date - 21)) h
  GROUP BY theme_id
)
SELECT
  n.theme_id, n.pack_id, t.label,
  n.record_count, n.source_count, n.persona_count, n.wtp_count,
  round(n.intensity_avg, 4), round(n.wtp_share, 4), round(n.solution_gap, 4), round(n.max_source_share, 4),
  n.first_seen, n.last_seen, round(n.velocity_ratio, 4),
  round(coalesce(n.frequency_n, 0), 4), round(n.velocity_n, 4), round(coalesce(n.intensity_n, 0), 4),
  round(n.wtp_n, 4), round(n.solution_gap_n, 4), round(n.reach_n, 4),
  n.w_frequency, n.w_velocity, n.w_intensity, n.w_wtp, n.w_solution_gap, n.w_reach,
  round(100 * ( n.w_frequency    * coalesce(n.frequency_n, 0)
              + n.w_velocity     * n.velocity_n
              + n.w_intensity    * coalesce(n.intensity_n, 0)
              + n.w_wtp          * n.wtp_n
              + n.w_solution_gap * n.solution_gap_n
              + n.w_reach        * n.reach_n ), 1) AS opportunity_score,
  n.gate_min_records, n.gate_min_sources, n.gate_min_personas, n.gate_min_wtp, n.gate_max_source_share,
  (   n.record_count     >= n.gate_min_records
  AND n.source_count     >= n.gate_min_sources
  AND n.persona_count    >= n.gate_min_personas
  AND n.wtp_count        >= n.gate_min_wtp
  AND n.max_source_share <= n.gate_max_source_share ) AS evidence_gate_passed,
  CASE
    WHEN n.first_seen >= (p_as_of::date - 30)       THEN 'emerging'::q2d.theme_status_kind
    WHEN n.velocity_ratio > 1.5                      THEN 'rising'::q2d.theme_status_kind
    WHEN coalesce(prev.two_weeks_declining, false)
         AND n.velocity_ratio < 0.7                  THEN 'declining'::q2d.theme_status_kind
    ELSE 'stable'::q2d.theme_status_kind
  END AS status,
  t.decision
FROM norm n
JOIN q2d.theme t ON t.theme_id = n.theme_id
LEFT JOIN prev ON prev.theme_id = n.theme_id
$$;

-- Convenience view at now()
CREATE OR REPLACE VIEW q2d.theme_score_current AS SELECT * FROM q2d.theme_scores(now());

CREATE OR REPLACE FUNCTION q2d.snapshot_theme_scores(p_as_of timestamptz DEFAULT now())
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE n integer;
BEGIN
  INSERT INTO q2d.theme_score_history
    (theme_id, as_of, record_count, source_count, persona_count, wtp_count, velocity_ratio,
     frequency_n, velocity_n, intensity_n, wtp_n, solution_gap_n, reach_n,
     opportunity_score, evidence_gate_passed, status, decision)
  SELECT theme_id, p_as_of::date, record_count, source_count, persona_count, wtp_count, velocity_ratio,
         frequency_n, velocity_n, intensity_n, wtp_n, solution_gap_n, reach_n,
         opportunity_score, evidence_gate_passed, status, decision
  FROM q2d.theme_scores(p_as_of)
  ON CONFLICT (theme_id, as_of) DO UPDATE SET
    record_count = EXCLUDED.record_count, source_count = EXCLUDED.source_count,
    persona_count = EXCLUDED.persona_count, wtp_count = EXCLUDED.wtp_count,
    velocity_ratio = EXCLUDED.velocity_ratio,
    frequency_n = EXCLUDED.frequency_n, velocity_n = EXCLUDED.velocity_n, intensity_n = EXCLUDED.intensity_n,
    wtp_n = EXCLUDED.wtp_n, solution_gap_n = EXCLUDED.solution_gap_n, reach_n = EXCLUDED.reach_n,
    opportunity_score = EXCLUDED.opportunity_score, evidence_gate_passed = EXCLUDED.evidence_gate_passed,
    status = EXCLUDED.status, decision = EXCLUDED.decision;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

-- ---------------------------------------------------------------------------
-- Spike alert: daily mentions above 2 standard deviations of the trailing 28-day mean
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION q2d.spike_alerts(p_day date DEFAULT current_date)
RETURNS TABLE (theme_id uuid, pack_id text, label text, day date, mentions bigint, mean_28d numeric, stddev_28d numeric)
LANGUAGE sql STABLE AS $$
WITH today AS (
  SELECT theme_id, pack_id, mentions FROM q2d.theme_daily WHERE day = p_day
),
trail28 AS (
  SELECT theme_id, avg(mentions)::numeric AS mean_28d, coalesce(stddev_samp(mentions), 0)::numeric AS stddev_28d
  FROM q2d.theme_daily
  WHERE day >= p_day - 28 AND day < p_day
  GROUP BY theme_id
)
SELECT t.theme_id, t.pack_id, th.label, p_day, t.mentions, tr.mean_28d, tr.stddev_28d
FROM today t
JOIN trail28 tr USING (theme_id)
JOIN q2d.theme th ON th.theme_id = t.theme_id
WHERE t.mentions > tr.mean_28d + 2 * tr.stddev_28d
  AND t.mentions >= 5
$$;

-- ---------------------------------------------------------------------------
-- What the dashboard refuses to show: themes below the gate on Top Opportunities,
-- and quotes from pii-flagged records. This view is the only thing Notion sync reads.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW q2d.dashboard_theme AS
SELECT s.*,
       (SELECT jsonb_agg(jsonb_build_object('quote', v.evidence_quote, 'source_url', v.source_url, 'published_at', v.published_at)
                         ORDER BY v.pain_severity DESC NULLS LAST, v.published_at DESC NULLS LAST)
        FROM (SELECT * FROM q2d.voice_record v
              WHERE v.theme_id = s.theme_id AND NOT v.pii_flag AND v.evidence_quote IS NOT NULL
              ORDER BY v.pain_severity DESC NULLS LAST, v.published_at DESC NULLS LAST
              LIMIT 5) v) AS top_quotes
FROM q2d.theme_score_current s
JOIN q2d.theme t ON t.theme_id = s.theme_id
WHERE t.human_reviewed;

-- Monthly spend per pack and in total, for the $200 alert and the $300 cap
CREATE OR REPLACE VIEW q2d.spend_month AS
SELECT date_trunc('month', started_at)::date AS month, pack_id, sum(cost_usd) AS cost_usd, sum(records_new) AS records_new,
       CASE WHEN sum(records_new) > 0 THEN round(sum(cost_usd) * 1000 / sum(records_new), 4) END AS usd_per_1000_records
FROM q2d.capture_run
GROUP BY ROLLUP (date_trunc('month', started_at)::date, pack_id);

COMMIT;
