-- ===================================================================
-- Stage 4 - Build the Threshold Engine
--
-- ADDITIVE AND IDEMPOTENT. Like 05_stage3_schema.sql, this file only ever
-- CREATEs IF NOT EXISTS and never touches a Stage 0 or Stage 3 table.
-- Re-running it cannot lose a proposal.
--
--   python main.py setup
-- ===================================================================

USE kri_system;

-- -------------------------------------------------------------------
-- indicator_observation - the measured history the statistical route needs
--
-- Stage 4 READS this. Stage 6 ("Turn On Live Tracking") is what POPULATES it.
-- It is created here because the calculator cannot compute a mean or a standard
-- deviation without it, and an empty table gives an honest answer ("no data,
-- cannot propose") instead of a fabricated one.
--
-- IT IS DELIBERATELY EMPTY. Nothing in this project invents observations - a
-- made-up history would produce a real-looking threshold with no basis, which is
-- the single worst failure this system could have.
-- -------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS indicator_observation (
  observation_id  BIGINT       NOT NULL AUTO_INCREMENT,
  indicator_id    VARCHAR(30)  NOT NULL,

  period_end      DATE         NOT NULL,        -- the period this value covers
  value           DECIMAL(18,4) NOT NULL,
  unit            ENUM('percent','count','hours','days','other') NOT NULL,

  source          VARCHAR(255) NULL,            -- which system it came from
  loaded_at       DATETIME     NOT NULL,
  is_estimate     TINYINT(1)   NOT NULL DEFAULT 0,  -- never counted as real history

  PRIMARY KEY (observation_id),
  UNIQUE KEY uq_obs_indicator_period (indicator_id, period_end),
  KEY idx_obs_indicator (indicator_id),
  CONSTRAINT fk_obs_indicator FOREIGN KEY (indicator_id)
    REFERENCES indicator (indicator_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- -------------------------------------------------------------------
-- threshold_proposal - one proposed green/amber/red threshold, awaiting Stage 5
--
-- A PROPOSAL, never an active threshold. Activation with an effective date and a
-- version number is Stage 5 (task 5.3), which does not exist yet. Nothing here
-- is live, and nothing here is evaluated against real data.
-- -------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS threshold_proposal (
  proposal_id       VARCHAR(40)  NOT NULL,      -- TP-20260805-001
  created_at        DATETIME     NOT NULL,
  created_by        VARCHAR(255) NOT NULL,

  indicator_id      VARCHAR(30)  NOT NULL,
  risk_id           VARCHAR(30)  NULL,          -- the risk it was accepted against
  source_session_id VARCHAR(40)  NULL,          -- the Stage 3 review it came from

  -- HOW the numbers were arrived at. This is the governance-critical column:
  --   binding        dictated by regulation / appetite / policy / SLA / an existing
  --                  approved threshold. No statistics, no AI. Task 4.1
  --   zero_tolerance one confirmed event is Red, never averaged. Task 4.2
  --   statistical    computed by the deterministic engine from observed history. Task 4.3
  --   blocked        nothing could be proposed - the reason is in blocked_reason
  route             ENUM('binding','zero_tolerance','statistical','blocked') NOT NULL,
  binding_source    ENUM('regulation','board_appetite','policy','contract_sla',
                         'existing_approved') NULL,

  -- The AI may recommend ONLY the method (task 4.4). method_source records who chose:
  -- 'rule' when the binding/zero-tolerance checks decided it before the AI was asked.
  method_code       VARCHAR(40)  NOT NULL,
  method_source     ENUM('rule','ai') NOT NULL,
  ai_rationale      TEXT         NULL,

  direction         ENUM('lower_is_better','higher_is_better') NOT NULL,

  -- statistical route only
  data_points_used  INT          NULL,
  data_window       VARCHAR(120) NULL,

  -- The arithmetic, in words, so a human can re-do it by hand. A threshold nobody
  -- can re-derive cannot be defended in front of a committee or an auditor.
  calc_trace        TEXT         NULL,

  zero_tolerance          TINYINT(1) NOT NULL DEFAULT 0,
  zero_tolerance_evidence TEXT       NULL,      -- the text that triggered it

  validation_status ENUM('passed','warnings','failed') NOT NULL,
  validation_notes  TEXT         NULL,

  status            ENUM('proposed','blocked','withdrawn') NOT NULL DEFAULT 'proposed',
  blocked_reason    TEXT         NULL,

  -- ---- human choice (the reviewer picks between computed options) --------------
  -- Several thresholds can be DERIVED for one indicator; exactly one is CHOSEN. The
  -- others are kept as recorded alternatives so "why this one and not that one" is
  -- answerable later.
  chosen            TINYINT(1)   NOT NULL DEFAULT 0,
  chosen_at         DATETIME     NULL,
  chosen_by         VARCHAR(255) NULL,
  chosen_reason     TEXT         NULL,        -- required when overriding the recommendation

  -- ---- recording schedule (how often the value gets captured) ------------------
  -- Defaults from indicator.frequency but the reviewer confirms it, because the
  -- library's frequency is often a range ("Monthly / Quarterly") and a schedule
  -- cannot be a range.
  record_frequency  ENUM('daily','weekly','fortnightly','monthly','quarterly',
                         'semiannual','annual','per_event') NULL,
  next_due          DATE         NULL,

  PRIMARY KEY (proposal_id),
  KEY idx_tp_indicator (indicator_id),
  KEY idx_tp_route (route),
  KEY idx_tp_status (status),
  CONSTRAINT fk_tp_indicator FOREIGN KEY (indicator_id)
    REFERENCES indicator (indicator_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- NOTE: source_session_id has no foreign key to review_session on purpose. A
-- threshold can legitimately be proposed for an indicator that was never put
-- through a Stage 3 review (e.g. re-basing an existing approved threshold), and a
-- FK would reject that.


-- -------------------------------------------------------------------
-- threshold_proposal_condition - the bands, one row per condition
--
-- Mirrors threshold_rule's shape rather than storing a flat green/amber/red triple,
-- because the real thresholds in this library are COMPOUND and MULTI-UNIT. Example,
-- IAM-KRI-001 amber:
--     "1 active leaver account beyond SLA"   (count)
--   OR "<=1% non-critical breach"            (percent)
--
-- Flattening that to one number would silently drop the privileged/critical
-- carve-outs - which is exactly the "accidental dilution of zero-tolerance rules"
-- that task 4.5 exists to prevent.
-- -------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS threshold_proposal_condition (
  condition_id      BIGINT       NOT NULL AUTO_INCREMENT,
  proposal_id       VARCHAR(40)  NOT NULL,

  band              ENUM('green','amber','red') NOT NULL,
  condition_seq     TINYINT      NOT NULL DEFAULT 1,
  metric_label      VARCHAR(255) NULL,

  operator          ENUM('>=','<=','>','<','=','between') NULL,
  value_low         DECIMAL(18,4) NULL,
  value_high        DECIMAL(18,4) NULL,
  unit              ENUM('percent','count','hours','days','other') NULL,
  join_to_next      ENUM('AND','OR') NULL,

  -- Provenance for the binding route: which threshold_rule row this was adopted
  -- from, unchanged. Not a FK - threshold_rule is rebuilt wholesale by the Stage 0
  -- loader, so a FK would block a reload.
  carried_from_rule_id INT       NULL,

  -- Conditions that cannot be reduced to a number, e.g. "any privileged leaver
  -- access". Kept as text rather than dropped or guessed at.
  qualitative_note  TEXT         NULL,
  needs_human       TINYINT(1)   NOT NULL DEFAULT 0,

  PRIMARY KEY (condition_id),
  KEY idx_tpc_proposal (proposal_id, band, condition_seq),
  CONSTRAINT fk_tpc_proposal FOREIGN KEY (proposal_id)
    REFERENCES threshold_proposal (proposal_id) ON DELETE CASCADE,

  -- Constraints enforced by the DATABASE, not only by validate.py. The application checks
  -- are richer - they know about direction, zero-tolerance scope and data adequacy - but
  -- they are one code path, and a threshold written by a future importer, a manual SQL fix
  -- or a bug would bypass them entirely. These three are the ones where a bad row is not
  -- merely wrong but UNINTERPRETABLE by Stage 6, so it must never reach the table.
  --
  -- MySQL 8.0.16+ enforces CHECK; earlier versions parse and ignore it, so this is a
  -- tightening on supported versions and harmless on older ones.

  -- A 'between' condition needs both ends. With value_high NULL, evaluate() cannot decide
  -- the band at all and every recorded value against it comes back UNKNOWN.
  CONSTRAINT ck_tpc_between_has_both_ends CHECK (
    operator <> 'between' OR value_high IS NOT NULL),

  -- A percentage outside 0-100 is not a measurement. validate.py fails these, but nothing
  -- stopped one being inserted by another route.
  CONSTRAINT ck_tpc_percent_range CHECK (
    unit <> 'percent' OR (
      (value_low  IS NULL OR (value_low  >= 0 AND value_low  <= 100)) AND
      (value_high IS NULL OR (value_high >= 0 AND value_high <= 100)))),

  -- An operator with no number is not a comparison. Either both are present (a numeric
  -- condition) or the condition is qualitative and must carry the text that explains it -
  -- a row with neither is a condition that says nothing and can never be evaluated.
  CONSTRAINT ck_tpc_condition_is_usable CHECK (
    (operator IS NOT NULL AND value_low IS NOT NULL)
    OR qualitative_note IS NOT NULL)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
