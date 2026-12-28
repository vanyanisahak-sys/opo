import asyncio
import time
import unittest
from unittest.mock import patch

import httpx

from usiar.providers import ChatGateway, ProviderCancelled, ProviderError, _parse_json_object


class ProviderParsingTests(unittest.TestCase):
    def test_parses_plain_json(self):
        self.assertEqual(_parse_json_object('{"hypotheses": []}'), {"hypotheses": []})

    def test_parses_json_fence(self):
        response = "```json" + chr(10) + '{ "candidates": [] }' + chr(10) + "```"
        self.assertEqual(_parse_json_object(response), {"candidates": []})

    def test_rejects_non_object(self):
        with self.assertRaises(ProviderError):
            _parse_json_object("[1, 2, 3]")


class ProviderRequestTests(unittest.TestCase):
    def test_calls_openai_compatible_endpoint_and_parses_response(self):
        async def handler(request):
            self.assertEqual(request.url.path, "/v1/chat/completions")
            self.assertEqual(request.headers["authorization"], "Bearer test-token")
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"hypotheses": []}'}}]},
            )

        gateway = ChatGateway(transport=httpx.MockTransport(handler))
        with patch.dict(
            "os.environ",
            {
                "USIAR_BASE_URL": "https://models.example/v1",
                "USIAR_MODEL": "test-model",
                "USIAR_API_KEY": "test-token",
            },
            clear=True,
        ):
            result = gateway.run_roles({"explorer": "system prompt"}, {"case": {"title": "test"}})

        self.assertEqual(result["explorer"]["hypotheses"], [])
        self.assertEqual(result["explorer"]["_provider"]["model"], "test-model")

    def test_cancellation_aborts_inflight_provider_request(self):
        started = []
        interrupted = []

        async def slow_handler(request):
            started.append(True)
            try:
                await asyncio.sleep(5)
            finally:
                interrupted.append(True)
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"hypotheses": []}'}}]},
            )

        gateway = ChatGateway(
            timeout=10,
            cancel_poll_interval=0.01,
            transport=httpx.MockTransport(slow_handler),
        )
        cancel_at = time.monotonic() + 0.1

        def cancel_check():
            return time.monotonic() >= cancel_at

        started_at = time.monotonic()
        with patch.dict(
            "os.environ",
            {"USIAR_BASE_URL": "https://models.example/v1", "USIAR_MODEL": "test-model"},
            clear=True,
        ):
            with self.assertRaises(ProviderCancelled):
                gateway.run_roles(
                    {"explorer": "system prompt", "theorist": "system prompt"},
                    {"case": {"title": "cancel this"}},
                    cancel_check=cancel_check,
                )

        self.assertTrue(started, "provider request never started")
        self.assertEqual(len(interrupted), len(started), "all in-flight request streams must be cancelled")
        self.assertLess(time.monotonic() - started_at, 2.0)

    def test_provider_response_size_is_bounded(self):
        async def handler(request):
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"value":"' + ("x" * 100) + '"}'}}]},
            )

        gateway = ChatGateway(
            max_response_bytes=30,
            transport=httpx.MockTransport(handler),
        )
        with patch.dict(
            "os.environ",
            {"USIAR_BASE_URL": "https://models.example/v1", "USIAR_MODEL": "test-model"},
            clear=True,
        ):
            result = gateway.run_roles({"explorer": "system prompt"}, {})

        self.assertIn("response exceeds configured size limit", result["_errors"]["explorer"])


if __name__ == "__main__":
    unittest.main()
