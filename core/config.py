"""Central configuration for the AI agent.

Loads settings from the environment / .env. NEVER hardcode secrets here.
  - LLM:      OPENROUTER_API_KEY (required), OPENROUTER_BASE_URL, OPENROUTER_MODEL, LLM_PROVIDER
  - DB:       KRI_DB_HOST/PORT/USER/PASS/NAME
  - Ranking:  INDICATOR_MIN_SCORE, INDICATOR_RELATIVE_DROP
  - Dedupe:   DEDUPE_NOMINATE_THRESHOLD, DEDUPE_SHORTLIST_THRESHOLD, DEDUPE_BATCH_SIZE

Every field uses `field(default_factory=...)` so the environment is read when a settings
object is CONSTRUCTED, not when this module is imported. Bare `os.environ.get(...)`
defaults are evaluated once at import and then frozen, which meant a test that set an
environment variable and then called `llm_settings()` silently received the stale value.
"""
import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw not in (None, "") else default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return float(raw) if raw not in (None, "") else default

try:
    from dotenv import load_dotenv
    # load .env from the project root (one level up from this file)
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
except Exception:
    pass


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_list(name: str, default=()) -> list:
    raw = os.environ.get(name, "")
    return [x.strip() for x in raw.split(",") if x.strip()] or list(default)


@dataclass
class LLMSettings:
    provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "openrouter"))
    base_url: str = field(default_factory=lambda: _env(
        "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"))
    api_key: str = field(default_factory=lambda: _env("OPENROUTER_API_KEY"))
    model: str = field(default_factory=lambda: _env(
        "OPENROUTER_MODEL", "anthropic/claude-sonnet-4.5"))
    # optional, only used for OpenRouter analytics headers
    app_title: str = field(default_factory=lambda: _env(
        "OPENROUTER_APP_TITLE", "CIB STRM Indicator Agent"))

    # Transient-failure handling. Several flows make many calls in sequence (duplicate
    # adjudication batches, per-indicator method recommendation), so one 429 used to abort
    # an entire run.
    timeout_seconds: float = field(default_factory=lambda: _env_float("LLM_TIMEOUT", 120.0))
    max_retries: int = field(default_factory=lambda: _env_int("LLM_MAX_RETRIES", 3))
    retry_base_seconds: float = field(
        default_factory=lambda: _env_float("LLM_RETRY_BASE_SECONDS", 1.5))
    retry_max_seconds: float = field(
        default_factory=lambda: _env_float("LLM_RETRY_MAX_SECONDS", 20.0))

    def require_key(self):
        if not self.api_key:
            raise RuntimeError(
                "No LLM API key found. Set OPENROUTER_API_KEY in your environment or .env."
            )
        return self


@dataclass
class DBSettings:
    host: str = field(default_factory=lambda: _env("KRI_DB_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _env_int("KRI_DB_PORT", 3306))
    user: str = field(default_factory=lambda: _env("KRI_DB_USER", "root"))
    password: str = field(default_factory=lambda: _env("KRI_DB_PASS"))
    database: str = field(default_factory=lambda: _env("KRI_DB_NAME", "kri_system"))


@dataclass
class RankingSettings:
    """Quality bar applied to the model's shortlist AFTER it replies.

    The prompt asks the model not to pad the list; it pads anyway - a mover-access
    risk came back with a firewall-recertification indicator scored 72, sitting in
    the same table as a genuine 95. So the floor is enforced in code, not asked for
    in words.

    min_score      absolute bar. Below it, a candidate is never a recommendation.
    relative_drop  how far below the TOP candidate a score may fall and still be a
                   recommendation. Catches the padding case above (95 -> 72 is a
                   23-point drop) which an absolute floor alone would let through,
                   because these self-reported scores bunch up at the high end.
    """
    min_score: float = field(
        default_factory=lambda: _env_float("INDICATOR_MIN_SCORE", 70.0))
    relative_drop: float = field(
        default_factory=lambda: _env_float("INDICATOR_RELATIVE_DROP", 20.0))


@dataclass
class DedupeSettings:
    """Thresholds for near-duplicate detection (see dedupe.py for the two-stage design).

    These are calibrated against the current 80-indicator library, where IDF weighting
    puts the median pair at 0.05 and the most similar pair at 0.38. Do not read them as
    percentages - 0.25 is a high score here, not a quarter-match.

    nominate_threshold   library scan: lexical bar for sending a pair to the LLM.
                         0.25 sits just under the cluster of genuinely interesting
                         pairs (0.25-0.38) and above the noise floor, where unrelated
                         indicators pair up on shared filler like "without owner".
    shortlist_threshold  live search: lexical bar for pairs the full scan has NOT yet
                         adjudicated. Must never exceed nominate_threshold, or a pair
                         the scan confirms as a duplicate can sit below the live warning
                         - which is what a bar of 0.28 did to IAM-KRI-007/IAM-RAI-017
                         (DUPLICATE at 0.264). Where a scan verdict exists it is used
                         instead of this bar, in both directions: confirmed duplicates
                         always warn, confirmed-distinct pairs never do.
    max_pairs            hard cap on pairs sent for adjudication, so a larger or more
                         repetitive library cannot silently multiply LLM cost. When it
                         bites, dedupe.py says so rather than quietly truncating.
    batch_size           pairs per adjudication call.

    IDF is relative to the library, so these numbers shift as the library grows. Both
    scan output and the report state where the threshold fell in the actual score
    distribution, so drift is visible rather than assumed away.
    """
    nominate_threshold: float = field(
        default_factory=lambda: _env_float("DEDUPE_NOMINATE_THRESHOLD", 0.25))
    shortlist_threshold: float = field(
        default_factory=lambda: _env_float("DEDUPE_SHORTLIST_THRESHOLD", 0.25))
    max_pairs: int = field(default_factory=lambda: _env_int("DEDUPE_MAX_PAIRS", 40))
    batch_size: int = field(default_factory=lambda: _env_int("DEDUPE_BATCH_SIZE", 8))


def llm_settings() -> LLMSettings:
    return LLMSettings()


def db_settings() -> DBSettings:
    return DBSettings()


def ranking_settings() -> RankingSettings:
    return RankingSettings()


def dedupe_settings() -> DedupeSettings:
    return DedupeSettings()

@dataclass
class NotifySettings:
    """How a breach notification actually leaves the machine.

    The default is `outbox`, which writes the message to a file and records it as QUEUED -
    never as delivered. That is deliberate: an alerting feature that logs success while
    sending nothing is worse than no alerting, because everyone then assumes somebody was
    told. Switching to `smtp` needs the bank's own mail server, which this project cannot
    assume, so it is configuration rather than code.
    """

    transport: str = field(
        default_factory=lambda: (_env("NOTIFY_TRANSPORT", "outbox") or "outbox").lower())
    default_to: list = field(default_factory=lambda: _env_list("NOTIFY_TO"))

    smtp_host: str = field(default_factory=lambda: _env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: _env_int("SMTP_PORT", 587))
    smtp_user: str = field(default_factory=lambda: _env("SMTP_USER"))
    smtp_password: str = field(default_factory=lambda: _env("SMTP_PASSWORD"))
    smtp_from: str = field(default_factory=lambda: _env("SMTP_FROM"))
    smtp_use_tls: bool = field(default_factory=lambda: _env_bool("SMTP_USE_TLS", True))
    smtp_use_ssl: bool = field(default_factory=lambda: _env_bool("SMTP_USE_SSL", False))
    smtp_timeout: float = field(default_factory=lambda: _env_float("SMTP_TIMEOUT", 20.0))


def notify_settings() -> NotifySettings:
    return NotifySettings()
