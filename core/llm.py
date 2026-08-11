"""Provider-agnostic LLM wrapper.

The rest of the app talks ONLY to the LLMClient interface, never to a vendor SDK.
Today the only implementation targets an OpenAI-compatible router (OpenRouter),
using plain HTTP so we are not locked to any one SDK. To add another provider,
implement LLMClient and wire it into make_llm().
"""
import json
import re
import requests

from core.config import LLMSettings, llm_settings


class LLMError(RuntimeError):
    pass


class LLMClient:
    """Interface. Implementations must provide chat()."""

    def chat(self, system, user, temperature=0.2, max_tokens=2000):
        raise NotImplementedError

    def chat_json(self, system, user, temperature=0.1, max_tokens=2000):
        """Call chat() and parse the reply as JSON, tolerating code fences / prose."""
        raw = self.chat(system, user, temperature=temperature, max_tokens=max_tokens)
        return _extract_json(raw), raw


class OpenRouterClient(LLMClient):
    def __init__(self, settings: LLMSettings):
        self.s = settings.require_key()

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
        try:
            r = requests.post(f"{self.s.base_url}/chat/completions",
                              headers=headers, json=payload, timeout=120)
        except requests.RequestException as e:
            raise LLMError(f"LLM request failed: {e}") from e
        if r.status_code != 200:
            raise LLMError(f"LLM HTTP {r.status_code}: {r.text[:500]}")
        data = r.json()
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as e:
            raise LLMError(f"Unexpected LLM response shape: {json.dumps(data)[:500]}") from e


def make_llm(settings: LLMSettings = None) -> LLMClient:
    settings = settings or llm_settings()
    if settings.provider == "openrouter":
        return OpenRouterClient(settings)
    raise LLMError(f"Unknown LLM provider: {settings.provider}")


def _extract_json(text):
    """Best-effort: parse a JSON object/array from a model reply."""
    text = text.strip()
    # strip ```json ... ``` fences
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # fall back to the first {...} or [...] block
    m = re.search(r"(\{.*\}|\[.*\])", text, flags=re.S)
    if m:
        return json.loads(m.group(1))
    raise LLMError(f"Could not parse JSON from LLM reply: {text[:300]}")
