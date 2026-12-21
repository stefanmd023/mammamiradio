"""Offline regression for OpenAI's completion-budget check on station startup."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from mammamiradio.core.config import ModelsSection
from mammamiradio.core.provider_checks import check_provider_keys


class OpenAIProbeBudgetTests(unittest.IsolatedAsyncioTestCase):
    def config(self):
        return SimpleNamespace(
            anthropic_api_key="",
            openai_api_key="synthetic-key",
            azure_speech_key="",
            azure_speech_region="",
            elevenlabs_api_key="",
            models=ModelsSection(
                catalog={"openai": {"mid": "example-creative", "small": "example-fast"}},
                routing={"banter": "creative", "transition": "fast"},
                profiles={"balanced": {"openai": {"creative": "mid", "fast": "small"}}},
            ),
        )

    async def probe(self, handler):
        client = httpx.AsyncClient
        transport = httpx.MockTransport(handler)

        def factory(*args, **kwargs):
            return client(*args, **kwargs, transport=transport)

        verdicts = []
        with patch("mammamiradio.core.provider_checks.httpx.AsyncClient", factory):
            result = await check_provider_keys(self.config(), on_ai_checked=verdicts.append)
        return result, verdicts

    async def test_budget_is_sufficient_for_both_routed_models(self):
        payloads = []

        def handler(request):
            self.assertEqual(request.url.path, "/v1/chat/completions")
            payload = json.loads(request.content)
            payloads.append(payload)
            self.assertNotIn("max_tokens", payload)
            if payload.get("max_completion_tokens", 0) < 32:
                return httpx.Response(400, json={"error": {
                    "type": "invalid_request_error",
                    "message": "Could not finish the message because max_tokens or model output limit was reached.",
                }})
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        result, verdicts = await self.probe(handler)
        self.assertTrue(result["providers"]["openai_chat"]["ok"])
        self.assertEqual([p["model"] for p in payloads], ["example-creative", "example-fast"])
        self.assertTrue(all(32 <= p["max_completion_tokens"] <= 256 for p in payloads))
        self.assertTrue(verdicts[0]["providers"]["openai_chat"]["ok"])
        self.assertNotIn("synthetic-key", str(result))

    async def test_real_auth_failure_is_not_treated_as_success(self):
        def handler(request):
            return httpx.Response(401, json={"error": {"message": "invalid_api_key synthetic-key"}})

        result, verdicts = await self.probe(handler)
        self.assertFalse(result["providers"]["openai_chat"]["ok"])
        self.assertEqual(result["providers"]["openai_chat"]["error_type"], "authentication_error")
        self.assertFalse(verdicts[0]["providers"]["openai_chat"]["ok"])
        self.assertNotIn("synthetic-key", str(result))


if __name__ == "__main__":
    unittest.main()
