-- ===================================================================
-- Stage 3 - Add the Human Check
-- Two tables recording who reviewed what, and what they decided.
--
-- ADDITIVE AND IDEMPOTENT. Unlike 01_schema.sql (which drops and recreates),
-- this file only ever CREATEs IF NOT EXISTS and never touches a Stage 0 table.
-- Re-running it cannot lose a review decision.
--
--   python main.py setup
-- ===================================================================

-- run_sql.py connects without a default database selected, so select it here
-- (same convention as 01_schema.sql).
USE kri_system;

-- -------------------------------------------------------------------
-- review_session - one row per "a human sat down and reviewed a risk"
-- -------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS review_session (
  session_id        VARCHAR(40)  NOT NULL,           -- RS-20260805-001
  created_at        DATETIME     NOT NULL,
  reviewer          VARCHAR(255) NOT NULL,

  -- what was asked
  risk_input        TEXT         NOT NULL,           -- verbatim, as typed
  input_type        ENUM('existing_risk','free_text') NOT NULL,
  risk_id           VARCHAR(30)  NULL,               -- resolved id, if it was one

  -- the conditions the AI ran under. Kept because re-running the agent later
  -- gives different wording and scores; without these the audit trail cannot
  -- explain why a candidate was shown where it was.
  model             VARCHAR(120) NULL,
  min_score         DECIMAL(5,2) NULL,
  relative_drop     DECIMAL(5,2) NULL,

  candidates_shown  INT          NOT NULL DEFAULT 0,
  no_good_match     TINYINT(1)   NOT NULL DEFAULT 0, -- the agent abstained
  agent_note        TEXT         NULL,

  -- 'abandoned' is never written: a session is only inserted once the reviewer saves, and
  -- an abandoned one therefore leaves no row at all. Kept in the enum rather than dropped
  -- because it is where a resumable, part-saved session would land if that is ever built -
  -- but it must not be read as a state the system currently produces.
  status            ENUM('completed','abandoned') NOT NULL DEFAULT 'completed',

  PRIMARY KEY (session_id),
  KEY idx_rs_risk (risk_id),
  KEY idx_rs_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- NOTE: risk_id deliberately has NO foreign key to `risk`. A reviewer may assess a
-- brand-new risk that is not in the library yet (the whole point of free-text intake),
-- and the library already contains one known orphan reference (TECH-TPR-02, Stage 0
-- finding 6.1). A FK here would reject legitimate reviews.


-- -------------------------------------------------------------------
-- review_decision - one row per candidate the reviewer ruled on
-- -------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS review_decision (
  decision_id       BIGINT       NOT NULL AUTO_INCREMENT,
  session_id        VARCHAR(40)  NOT NULL,
  indicator_id      VARCHAR(30)  NOT NULL,

  -- 'deferred' is task 3.2's "request more evidence"
  decision          ENUM('accepted','rejected','deferred') NOT NULL,
  reviewer_note     TEXT         NULL,
  decided_at        DATETIME     NOT NULL,

  -- A SNAPSHOT of what the AI said at the moment of the decision. Duplicated from
  -- the agent's output on purpose: the AI is not deterministic, so re-running it
  -- would not reproduce these values, and an audit trail that cannot be reproduced
  -- has to carry its own evidence.
  band              ENUM('recommended','weak') NOT NULL,
  rank_shown        INT          NULL,
  ai_score          DECIMAL(5,2) NULL,
  ai_rationale      TEXT         NULL,
  early_warning     TINYINT(1)   NULL,
  already_linked    TINYINT(1)   NOT NULL DEFAULT 0,
  id_type_conflict  TINYINT(1)   NOT NULL DEFAULT 0,

  PRIMARY KEY (decision_id),
  UNIQUE KEY uq_session_indicator (session_id, indicator_id),
  KEY idx_rd_decision (decision),
  KEY idx_rd_indicator (indicator_id),
  CONSTRAINT fk_rd_session FOREIGN KEY (session_id)
    REFERENCES review_session (session_id) ON DELETE CASCADE,
  CONSTRAINT fk_rd_indicator FOREIGN KEY (indicator_id)
    REFERENCES indicator (indicator_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Rejections and deferrals are stored, not just acceptances (task 3.4). The rejected
-- rows are the more useful half for improving the ranker - they are the cases where
-- the AI was confident and a human disagreed.
