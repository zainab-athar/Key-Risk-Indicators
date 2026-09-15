"""Provider-agnostic LLM wrapper.

The rest of the app talks ONLY to the LLMClient interface, never to a vendor SDK.
Today the only implementation targets an OpenAI-compatible router (OpenRouter),
using plain HTTP so we are not locked to any one SDK. To add another provider,
implement LLMClient and wire it into make_llm().

Two behaviours worth knowing:

  RETRIES. A single transient 429 or 5xx used to abort a whole run. Several flows make
  many calls in sequence (duplicate adjudication batches, per-indicator method
  recommendation), so the chance of meeting one transient failure across a run is real.
  Retries are bounded, use exponential backoff with jitter, and honour Retry-After.

  USAGE LOGGING. Every call logs its model, latency and token counts at INFO. The project
  caps duplicate-scan cost carefully; without this there was no way to see what was
  actually spent.
"""
import json
import logging
import random
import re
import time

import requests

from core.config import LLMSettings, llm_settings

_log = logging.getLogger("core.llm")

# transient conditions worth retrying; anything else is a real error and fails fast
_RETRY_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})


class LLMError(RuntimeError):
    pass


class LLMClient:
    """Interface. Implementations must provide chat() and expose model."""

    @property
    def model(self) -> str:
        """The model identifier, for logging and audit records.

        Exposed on the interface because callers were reaching through to
        `client.s.model`, coupling them to OpenRouterClient's internals.
        """
        raise NotImplementedError

    def chat(self, system, user, temperature=0.2, max_tokens=2000):
        raise NotImplementedError

    def chat_json(self, system, user, temperature=0.1, max_tokens=2000):
        """Call chat() and parse the reply as JSON, tolerating code fences / prose."""
        raw = self.chat(system, user, temperature=temperature, max_tokens=max_tokens)
        return _extract_json(raw), raw


class OpenRouterClient(LLMClient):
    def __init__(self, settings: LLMSettings):
        self.s = settings.require_key()

    @property
    def model(self) -> str:
        return self.s.model

    def chat(self, system, user, temperature=0.2, max_tokens=2000):
        headers = {
            "Authorization": f"Bearer {self.s.api_key}",
            "Content-Type": "application/json",
            # OpenRouter-specific (optional) attribution headers
            "X-Title": self.s.app_title,
        }
        payload = {
            "model": self.s.model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        url = f"{self.s.base_url}/chat/completions"
        attempts = max(1, self.s.max_retries + 1)
        started = time.monotonic()
        last_error = ""

        for attempt in range(1, attempts + 1):
            try:
                r = requests.post(url, headers=headers, json=payload,
                                  timeout=self.s.timeout_seconds)
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt == attempts:
                    raise LLMError(f"LLM request failed after {attempt} attempt(s): "
                                   f"{last_error}") from exc
                self._wait(attempt, None, last_error)
                continue

            if r.status_code == 200:
                return self._content(r, started, attempt)

            last_error = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code not in _RETRY_STATUS or attempt == attempts:
                raise LLMError(f"LLM {last_error}")
            self._wait(attempt, r.headers.get("Retry-After"), last_error)

        raise LLMError(f"LLM request failed: {last_error}")   # pragma: no cover

    def _wait(self, attempt: int, retry_after: str | None, reason: str) -> None:
        """Exponential backoff with jitter, capped. Honours Retry-After when present."""
        delay = self.s.retry_base_seconds * (2 ** (attempt - 1))
        if retry_after:
            try:
                delay = max(delay, float(retry_after))
            except ValueError:
                pass
        delay = min(delay, self.s.retry_max_seconds)
        delay += random.uniform(0, delay * 0.25)          # jitter: avoid lockstep retries
        _log.warning("LLM attempt %d failed (%s); retrying in %.1fs", attempt, reason, delay)
        time.sleep(delay)

    def _content(self, response, started: float, attempt: int) -> str:
        elapsed = time.monotonic() - started
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError(f"LLM returned non-JSON body: {response.text[:300]}") from exc
        usage = data.get("usage") or {}
        _log.info("LLM ok model=%s attempt=%d %.2fs prompt=%s completion=%s total=%s",
                  self.s.model, attempt, elapsed,
                  usage.get("prompt_tokens", "?"), usage.get("completion_tokens", "?"),
                  usage.get("total_tokens", "?"))
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(
                f"Unexpected LLM response shape: {json.dumps(data)[:500]}") from exc


def make_llm(settings: LLMSettings = None) -> LLMClient:
    settings = settings or llm_settings()
    if settings.provider == "openrouter":
        return OpenRouterClient(settings)
    raise LLMError(f"Unknown LLM provider: {settings.provider}")


def _extract_json(text):
    """Best-effort: parse a JSON object/array from a model reply.

    Tries, in order: the whole reply, a fenced block, then a brace-matched span scanned
    from each opening brace. The last step used to be a greedy `\\{.*\\}` which spanned
    from the first brace to the LAST one anywhere in the reply, so trailing prose
    containing a brace swallowed the payload. Scanning with a depth counter takes the
    first *balanced* object instead.
    """
    text = (text or "").strip()

    for candidate in _json_candidates(text):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise LLMError(f"Could not parse JSON from LLM reply: {text[:300]}")


def _json_candidates(text):
    """Yield progressively more forgiving slices that might be the JSON payload."""
    yield text

    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if fence:
        yield fence.group(1).strip()

    for start, opener in enumerate(text):
        if opener not in "{[":
            continue
        closer = "}" if opener == "{" else "]"
        depth, in_string, escaped = 0, False, False
        for end in range(start, len(text)):
            ch = text[end]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    yield text[start:end + 1]
                    break
