-- ===================================================================
-- Stage 5 - Formal sign-off, and Stage 6's breach register
--
-- ADDITIVE AND IDEMPOTENT. Only ever CREATEs IF NOT EXISTS, and never touches a
-- Stage 0, 3 or 4 table. Re-running it cannot lose an approval or a breach.
--
--   python main.py setup
-- ===================================================================

USE kri_system;

-- -------------------------------------------------------------------
-- threshold_approval - what turns a PROPOSAL into an approved, effective-dated rule
--
-- Until this table had rows, every threshold in the system was a proposal by the
-- system's own account, which meant it could not be the system of record no matter
-- how good the reasoning behind each entry was.
--
-- SUPERSEDED VERSIONS ARE RETAINED, never overwritten. Each approval carries a
-- version, an effective_from and an effective_to; approving a replacement closes the
-- previous one by setting effective_to and status='superseded'. The question an
-- auditor actually asks is "what threshold was in force on this date, and who
-- approved it?" - and that can only be answered if the old rows are still there.
-- -------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS threshold_approval (
  approval_id     VARCHAR(30)  NOT NULL,        -- TA-YYYYMMDD-NNN
  proposal_id     VARCHAR(40)  NOT NULL,        -- the proposal that was approved
  indicator_id    VARCHAR(30)  NOT NULL,
  risk_id         VARCHAR(30)  NULL,

  version         INT          NOT NULL DEFAULT 1,   -- per indicator, from 1
  status          ENUM('approved','superseded','withdrawn')
                               NOT NULL DEFAULT 'approved',

  -- WHO approved it. Not the same field as the proposal's chosen_by: setting a
  -- threshold and approving it are two different acts by design, and collapsing them
  -- would remove the only independent check in the chain.
  approved_by     VARCHAR(255) NOT NULL,
  approved_at     DATETIME     NOT NULL,
  approval_note   TEXT         NULL,

  -- Recorded when the approver IS the person who chose the threshold. Permitted,
  -- because a pilot may have one user - but never silently: a self-approval must
  -- carry a written reason and is reported as such.
  self_approval_reason TEXT    NULL,

  effective_from  DATE         NOT NULL,
  effective_to    DATE         NULL,            -- NULL = currently in force

  supersedes_approval_id VARCHAR(30) NULL,
  withdrawn_by    VARCHAR(255) NULL,
  withdrawn_at    DATETIME     NULL,
  withdrawn_reason TEXT        NULL,

  -- One IN-FORCE approval per indicator, enforced by the database rather than by
  -- application code alone. Two effective approvals would leave Stage 6 unable to say
  -- which rule a recorded value should be judged against - the same ambiguity the
  -- chosen-threshold guard exists to prevent, one stage further on.
  in_force_indicator_id VARCHAR(30)
      AS (CASE WHEN status = 'approved' AND effective_to IS NULL
               THEN indicator_id ELSE NULL END) STORED,

  PRIMARY KEY (approval_id),
  UNIQUE KEY uq_one_in_force_per_indicator (in_force_indicator_id),
  KEY idx_ta_indicator (indicator_id, version),
  KEY idx_ta_proposal (proposal_id),
  KEY idx_ta_effective (effective_from, effective_to)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- -------------------------------------------------------------------
-- breach_event - the rest of Stage 6: a Red does not vanish into a screen
--
-- Before this, an indicator going Red produced a colour on a table and nothing else.
-- The use case exists to produce a GOVERNED breach response, so a breach now becomes
-- a durable, assignable, acknowledgeable record with the escalation route captured on
-- it - and, where the paper requires it, a flag that a 5x5 impact and likelihood
-- reassessment is due.
--
-- WHAT THIS IS NOT: it does not send email or post to Teams. Transport is an
-- integration, and claiming to alert while sending nothing would be worse than the
-- gap it replaces. What it guarantees is that no breach is lost, every breach names
-- who must act, and outstanding ones can be listed at any time.
-- -------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS breach_event (
  event_id        VARCHAR(30)  NOT NULL,        -- BE-YYYYMMDD-NNN
  indicator_id    VARCHAR(30)  NOT NULL,
  risk_id         VARCHAR(30)  NULL,
  proposal_id     VARCHAR(40)  NULL,            -- the threshold it breached
  approval_id     VARCHAR(30)  NULL,            -- the approved version, if any

  period_end      DATE         NOT NULL,
  observed_value  DECIMAL(18,4) NULL,
  unit            VARCHAR(20)  NULL,

  -- The band the period earned on its own, and the band after the persistence rule.
  -- Kept apart: three consecutive ambers convert to Red, and a report has to be able
  -- to say both "this period was amber" and "but it has been amber three times".
  recorded_band   ENUM('green','amber','red','UNKNOWN') NOT NULL,
  effective_band  ENUM('green','amber','red','UNKNOWN') NOT NULL,
  escalation_trigger ENUM('single_red','persistent_amber') NOT NULL,
  amber_run       INT          NOT NULL DEFAULT 0,

  -- The governed follow-up the concept paper requires.
  requires_reassessment TINYINT(1) NOT NULL DEFAULT 0,
  reassessment_reason TEXT     NULL,
  breach_action   TEXT         NULL,            -- carried from the threshold record
  escalation_route TEXT        NULL,
  breach_owner    VARCHAR(255) NULL,
  residual_risk_consequence TEXT NULL,

  detected_at     DATETIME     NOT NULL,
  status          ENUM('open','acknowledged','closed') NOT NULL DEFAULT 'open',
  acknowledged_by VARCHAR(255) NULL,
  acknowledged_at DATETIME     NULL,
  closure_note    TEXT         NULL,
  closed_by       VARCHAR(255) NULL,
  closed_at       DATETIME     NULL,

  -- One breach per indicator per period. Re-recording a period CORRECTS the value
  -- (Stage 6 is keyed that way), so it must correct the breach rather than raise a
  -- second one - otherwise a typo and its correction both sit in the register.
  PRIMARY KEY (event_id),
  UNIQUE KEY uq_breach_period (indicator_id, period_end),
  KEY idx_be_status (status, detected_at),
  KEY idx_be_indicator (indicator_id, period_end)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
