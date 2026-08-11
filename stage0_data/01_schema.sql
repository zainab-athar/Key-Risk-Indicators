-- =============================================================================
-- AI Agent for Indicator Identification & Threshold Recommendation (CIB STRM)
-- Schema 01 - Core data foundation (MySQL 8.x / InnoDB)
--
-- Design principle: "AI recommends. Rules calculate. Data proves. Humans approve."
-- This schema holds the four working-set sheets in queryable form and, critically,
-- restructures the free-text threshold into machine-evaluable numeric rules WITHOUT
-- losing the original text.
--
-- Notes:
--  * utf8mb4 is required - the source data contains >=, <=, -> and other symbols.
--  * Placeholder fields (data owner, data source, threshold basis) carry explicit
--    "confirmed" metadata so AI-suggested values are never mistaken for human-signed ones.
--  * Multi-value text fields are normalised into child tables for real joins.
--  * Run this whole file once in MySQL Workbench. It is idempotent (DROP + CREATE).
-- =============================================================================

CREATE DATABASE IF NOT EXISTS kri_system
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;
USE kri_system;

SET FOREIGN_KEY_CHECKS = 0;
DROP TABLE IF EXISTS threshold_rule;
DROP TABLE IF EXISTS risk_indicator_map;
DROP TABLE IF EXISTS indicator_department;
DROP TABLE IF EXISTS indicator_control;
DROP TABLE IF EXISTS indicator_risk_theme;
DROP TABLE IF EXISTS risk_department;
DROP TABLE IF EXISTS risk_control;
DROP TABLE IF EXISTS indicator;
DROP TABLE IF EXISTS risk;
DROP TABLE IF EXISTS taxonomy;
SET FOREIGN_KEY_CHECKS = 1;

-- -----------------------------------------------------------------------------
-- TAXONOMY  (207 rows) - the controlled vocabulary.
-- Stored as-is. NOT force-joined to the libraries yet: the Taxonomy L1/L2 labels
-- are a different axis from the libraries' L1/L2 (see steps.json task 1.5).
-- -----------------------------------------------------------------------------
-- NOTE: taxonomy_id is NOT globally unique in the source (IDs restart per domain, e.g.
-- TAX-L1-001 is reused for IAM and for SOC). We use a surrogate PK and keep taxonomy_id
-- as a non-unique attribute so no rows are dropped; the duplicate codes are reported as a
-- data-quality finding for human resolution (steps.json task 1.5), not silently merged.
CREATE TABLE taxonomy (
  tax_row_id      INT          NOT NULL AUTO_INCREMENT,
  taxonomy_id     VARCHAR(20)  NOT NULL,
  level           ENUM('L1','L2','L3') NOT NULL,
  l1_domain       VARCHAR(255) NULL,
  l2_process      VARCHAR(255) NULL,
  l3_activity     VARCHAR(255) NULL,
  department      VARCHAR(255) NULL,
  owner_role      VARCHAR(512) NULL,
  system_app      VARCHAR(512) NULL,
  PRIMARY KEY (tax_row_id),
  KEY idx_tax_code (taxonomy_id),
  KEY idx_tax_level (level),
  KEY idx_tax_l1 (l1_domain),
  KEY idx_tax_dept (department)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- RISK  (201 rows) - the reference set of known risks.
-- -----------------------------------------------------------------------------
CREATE TABLE risk (
  risk_id             VARCHAR(30)  NOT NULL,
  title               VARCHAR(512) NOT NULL,
  statement           TEXT         NULL,        -- Cause -> Event -> Impact
  risk_category       VARCHAR(255) NULL,
  l1_domain           VARCHAR(255) NULL,        -- risk-lens axis (Security/Operational/Technology Risk)
  l2_category         VARCHAR(255) NULL,
  l3_category         VARCHAR(255) NULL,
  inherent_impact     TINYINT      NULL,        -- 1-5
  inherent_likelihood TINYINT      NULL,        -- 1-5
  inherent_band       VARCHAR(50)  NULL,
  residual_impact     TINYINT      NULL,
  residual_likelihood TINYINT      NULL,
  residual_band       VARCHAR(50)  NULL,
  risk_owner          VARCHAR(512) NULL,        -- multi-value; also split into risk_owner table? kept verbatim here
  linked_indicator_ids TEXT        NULL,        -- verbatim from Risk_Library; canonical joins use risk_indicator_map
  governance_route    VARCHAR(512) NULL,
  validation_required VARCHAR(10)  NULL,
  source_reference    VARCHAR(512) NULL,
  PRIMARY KEY (risk_id),
  KEY idx_risk_l1 (l1_domain),
  KEY idx_risk_l2 (l2_category),
  KEY idx_risk_band (residual_band)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- INDICATOR  (80 rows) - the catalogue the AI searches.
-- data_source / data_owner / threshold_basis are AI-SUGGESTED PLACEHOLDERS:
-- each carries *_confirmed flags so nothing is treated as signed-off until a human says so.
-- -----------------------------------------------------------------------------
CREATE TABLE indicator (
  indicator_id            VARCHAR(30)  NOT NULL,
  name                    VARCHAR(512) NOT NULL,
  indicator_type          ENUM('KRI','KCI','RAI') NOT NULL,
  risk_theme_raw          VARCHAR(512) NULL,     -- verbatim "Risk Theme (L2 Category)" (24 labels, not taxonomy-aligned yet)
  example_risk_scenario   TEXT         NULL,
  definition              TEXT         NULL,
  formula                 TEXT         NULL,
  unit                    ENUM('Percentage','Count','Hours / days as defined','Other') NULL,
  frequency               VARCHAR(100) NULL,

  -- ---- placeholder fields + confirmation metadata ----
  data_source             VARCHAR(512) NULL,
  data_source_confirmed   BOOLEAN NOT NULL DEFAULT FALSE,
  data_owner              VARCHAR(255) NULL,
  data_owner_confirmed    BOOLEAN NOT NULL DEFAULT FALSE,
  threshold_basis         ENUM('SLA','Historical Average','Risk Appetite','Other') NULL,
  threshold_basis_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
  confirmed_by            VARCHAR(255) NULL,     -- who signed off the placeholders
  confirmed_date          DATE         NULL,

  -- ---- threshold: raw text ALWAYS retained; parsed form lives in threshold_rule ----
  threshold_raw           TEXT         NULL,     -- original "Green / Amber / Red" string, verbatim

  evidence_requirement    TEXT         NULL,
  trigger_action          TEXT         NULL,
  escalation_route        TEXT         NULL,
  report_to               VARCHAR(512) NULL,
  status                  VARCHAR(50)  NULL,     -- Active / Proposed - Not Active / ...
  validation_required     VARCHAR(10)  NULL,
  source_reference        VARCHAR(512) NULL,
  PRIMARY KEY (indicator_id),
  KEY idx_ind_type (indicator_type),
  KEY idx_ind_theme (risk_theme_raw),
  KEY idx_ind_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- RISK_INDICATOR_MAP  (251 rows) - the normalised join. Use THIS for lookups,
-- never the parsed text of indicator.risk_theme_raw (per the Legend sheet).
-- FK to risk is intentionally OMITTED: TECH-TPR-02 is referenced here but absent
-- from Risk_Library (steps.json task 1.6). We keep the row and flag it rather than
-- letting a constraint silently reject/hide it.
-- -----------------------------------------------------------------------------
CREATE TABLE risk_indicator_map (
  map_id          VARCHAR(20)  NOT NULL,
  risk_id         VARCHAR(30)  NOT NULL,
  risk_title      VARCHAR(512) NULL,
  indicator_id    VARCHAR(30)  NOT NULL,
  indicator_name  VARCHAR(512) NULL,
  indicator_type  ENUM('KRI','KCI','RAI') NULL,
  mapping_source  VARCHAR(255) NULL,
  risk_exists     BOOLEAN NOT NULL DEFAULT TRUE,   -- FALSE flags orphan refs like TECH-TPR-02
  PRIMARY KEY (map_id),
  KEY idx_map_risk (risk_id),
  KEY idx_map_ind (indicator_id),
  CONSTRAINT fk_map_indicator FOREIGN KEY (indicator_id)
    REFERENCES indicator (indicator_id) ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- THRESHOLD_RULE - THE restructured threshold. One indicator -> many rows.
-- A band ("Green: 0 privileged AND <=2% standard") becomes TWO rows joined by AND.
-- This is what lets the Stage-6 evaluator check every condition, not just one number,
-- and is what prevents accidental dilution of zero-tolerance rules.
-- Rows with parse_confidence='low' are the human-review queue for task 1.4.
-- -----------------------------------------------------------------------------
CREATE TABLE threshold_rule (
  rule_id          INT          NOT NULL AUTO_INCREMENT,
  indicator_id     VARCHAR(30)  NOT NULL,
  band             ENUM('green','amber','red') NOT NULL,
  condition_seq    TINYINT      NOT NULL DEFAULT 1,   -- order of conditions within a band
  metric_label     VARCHAR(255) NULL,                 -- e.g. "privileged dormant accounts"
  operator         ENUM('>=','<=','>','<','=','between') NULL,
  value_low        DECIMAL(14,4) NULL,
  value_high       DECIMAL(14,4) NULL,                -- used for 'between' / ranges like ">2% to 5%"
  unit             ENUM('percent','count','hours','days','other') NULL,
  join_to_next     ENUM('AND','OR') NULL,             -- how this condition combines with the next in the band
  parse_confidence ENUM('high','low') NOT NULL DEFAULT 'low',
  raw_fragment     TEXT         NULL,                 -- exact source text this row was parsed from
  PRIMARY KEY (rule_id),
  KEY idx_thr_indicator (indicator_id),
  KEY idx_thr_band (band),
  KEY idx_thr_conf (parse_confidence),
  CONSTRAINT fk_thr_indicator FOREIGN KEY (indicator_id)
    REFERENCES indicator (indicator_id) ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- -----------------------------------------------------------------------------
-- Normalised child tables for multi-value text fields (semicolon-delimited in source).
-- These make "which indicators touch dept X / control Y" real joins instead of LIKE scans.
-- No FK to a controls table: no control library sheet exists yet, so control IDs are
-- stored as references only.
-- -----------------------------------------------------------------------------
CREATE TABLE indicator_department (
  indicator_id  VARCHAR(30)  NOT NULL,
  department    VARCHAR(255) NOT NULL,
  PRIMARY KEY (indicator_id, department),
  CONSTRAINT fk_inddept_ind FOREIGN KEY (indicator_id)
    REFERENCES indicator (indicator_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE indicator_control (
  indicator_id  VARCHAR(30)  NOT NULL,
  control_id    VARCHAR(30)  NOT NULL,
  PRIMARY KEY (indicator_id, control_id),
  CONSTRAINT fk_indctrl_ind FOREIGN KEY (indicator_id)
    REFERENCES indicator (indicator_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE indicator_risk_theme (
  indicator_id  VARCHAR(30)  NOT NULL,
  risk_theme    VARCHAR(255) NOT NULL,   -- one theme per row (source packs several per cell)
  PRIMARY KEY (indicator_id, risk_theme),
  CONSTRAINT fk_indtheme_ind FOREIGN KEY (indicator_id)
    REFERENCES indicator (indicator_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE risk_department (
  risk_id     VARCHAR(30)  NOT NULL,
  department  VARCHAR(255) NOT NULL,
  PRIMARY KEY (risk_id, department),
  CONSTRAINT fk_riskdept_risk FOREIGN KEY (risk_id)
    REFERENCES risk (risk_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE risk_control (
  risk_id     VARCHAR(30)  NOT NULL,
  control_id  VARCHAR(30)  NOT NULL,
  PRIMARY KEY (risk_id, control_id),
  CONSTRAINT fk_riskctrl_risk FOREIGN KEY (risk_id)
    REFERENCES risk (risk_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =============================================================================
-- End of schema 01. Data loading is a separate step (02_load_*.sql / loader script).
-- =============================================================================
