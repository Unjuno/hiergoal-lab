"""Transport contract tests: all responses are mocked, with no API connection."""
import io
import json
import os
import unittest
from unittest.mock import patch
import urllib.error

from transport import APIError, NoRedirect, Responses, TransportError

LIMITS = {"endpoint": "https://api.openai.com/v1/responses", "model": "gpt-6-luna",
          "reasoning": "low", "max_output_tokens": 1000, "max_request_bytes": 24000,
          "request_timeout_seconds": 90}
BODY = {"model": "gpt-6-luna", "store": False, "reasoning": {"effort": "low"},
        "max_output_tokens": 1000, "instructions": "Return only the required JSON object.",
        "input": "{}", "text": {"format": {"type": "json_object"}}}
SECRET = "sk-test-fixture-not-a-real-secret-0001"


def envelope(**changes):
    obj = {"model": "gpt-6-luna-2026-12-01", "id": "resp_fixture_01", "status": "completed",
           "usage": {"input_tokens": 100, "output_tokens": 20},
           "output": [{"type": "message", "content": [{"type": "output_text", "text": '{"actions":["release"]}'}]}]}
    obj.update(changes)
    return obj


class Opener:
    def __init__(self, values):
        self.values, self.requests = list(values), []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        value = self.values.pop(0)
        if isinstance(value, Exception):
            raise value
        return io.BytesIO(value if isinstance(value, bytes) else json.dumps(value).encode())


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"OPENAI_API_KEY": SECRET, "OPENAI_BASE_URL": ""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_no_approval_or_credentials_or_alternate_endpoint(self):
        opener = Opener([])
        with self.assertRaises(ValueError):
            Responses(limits=LIMITS, opener=opener)
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with self.assertRaises(ValueError):
                Responses(approved=True, limits=LIMITS, opener=opener)
        with patch.dict(os.environ, {"OPENAI_BASE_URL": "https://example.invalid/v1"}):
            with self.assertRaises(ValueError):
                Responses(approved=True, limits=LIMITS, opener=opener)
        self.assertEqual(opener.requests, [])

    def test_success_and_incomplete_preserve_usage_without_additional_call(self):
        opener = Opener([envelope(), envelope(id="resp_fixture_02", status="incomplete")])
        client = Responses(approved=True, limits=LIMITS, opener=opener)
        first = client(BODY)
        second = client(BODY)
        self.assertEqual(first["input_tokens"], 100)
        self.assertEqual(second["status"], "incomplete")
        self.assertEqual(second["output_tokens"], 20)
        self.assertEqual(client.observed, "gpt-6-luna-2026-12-01")
        self.assertEqual(len(opener.requests), 2)
        request, timeout = opener.requests[0]
        self.assertEqual(request.full_url, LIMITS["endpoint"])
        self.assertEqual(timeout, 90)
        self.assertEqual(json.loads(request.data), BODY)

    def test_request_contract_rejected_before_io(self):
        opener = Opener([])
        client = Responses(approved=True, limits=LIMITS, opener=opener)
        changes = [{"model": "different-model"}, {"store": True}, {"max_output_tokens": True},
                   {"max_output_tokens": 1001}, {"input": "x" * 24000},
                   {"input": SECRET}, {"reasoning": {"effort": "high"}}, {"tools": []}]
        for change in changes:
            with self.subTest(change=list(change)):
                with self.assertRaises(ValueError):
                    client({**BODY, **change})
        self.assertEqual(opener.requests, [])

    def test_http_error_is_redacted_and_not_retried(self):
        err = urllib.error.HTTPError(LIMITS["endpoint"], 401, SECRET,
              {"x-request-id": "req_fixture_01"}, io.BytesIO(json.dumps({
                  "error": {"message": SECRET, "code": "expired_secret_key", "type": "invalid_request_error"}
              }).encode()))
        opener = Opener([err, envelope()])
        client = Responses(approved=True, limits=LIMITS, opener=opener)
        with self.assertRaises(APIError) as caught:
            client(BODY)
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(caught.exception.evidence["http_status"], 401)
        self.assertFalse(caught.exception.evidence["usage_known"])
        self.assertNotIn(SECRET, str(caught.exception) + json.dumps(caught.exception.evidence))

    def test_transport_failure_and_redirect_stop_without_retry(self):
        for exc in (TimeoutError(SECRET), urllib.error.URLError(SECRET), TransportError(SECRET)):
            with self.subTest(error=type(exc).__name__):
                opener = Opener([exc, envelope()])
                client = Responses(approved=True, limits=LIMITS, opener=opener)
                with self.assertRaises(APIError) as caught:
                    client(BODY)
                self.assertEqual(len(opener.requests), 1)
                self.assertNotIn(SECRET, str(caught.exception) + json.dumps(caught.exception.evidence))
        with self.assertRaises(TransportError):
            NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.invalid/")

    def test_invalid_envelopes_do_not_accept_or_fallback(self):
        bad = [b"not-json", b"x" * 2_000_001, [], envelope(usage={"input_tokens": True, "output_tokens": 20}),
               envelope(model="qwen"), envelope(id=SECRET), envelope(status="failed"),
               envelope(output={}), envelope(output=[{"type": "message", "content": None}])]
        for value in bad:
            with self.subTest(kind=type(value).__name__):
                opener = Opener([value, envelope()])
                client = Responses(approved=True, limits=LIMITS, opener=opener)
                with self.assertRaises(APIError):
                    client(BODY)
                self.assertEqual(len(opener.requests), 1)
                self.assertIsNone(client.observed)

    def test_model_version_must_match_screen_and_remain_stable(self):
        opener = Opener([envelope(), envelope(model="gpt-6-luna-2026-12-02")])
        client = Responses(approved=True, limits=LIMITS, opener=opener,
                           expected_model="gpt-6-luna-2026-12-01")
        client(BODY)
        with self.assertRaises(APIError) as caught:
            client(BODY)
        self.assertEqual(caught.exception.evidence["kind"], "MODEL_IDENTITY_CHANGED")
        self.assertTrue(caught.exception.evidence["usage_known"])
        self.assertEqual(caught.exception.evidence["input_tokens"], 100)

    def test_evaluation_first_response_must_match_observed_screen_model(self):
        opener = Opener([envelope(model="gpt-6-luna-2026-12-02"), envelope()])
        client = Responses(approved=True, limits=LIMITS, opener=opener,
                           expected_model="gpt-6-luna-2026-12-01")
        self.assertEqual(opener.requests, [])
        with self.assertRaises(APIError) as caught:
            client(BODY)
        self.assertEqual(caught.exception.evidence["kind"], "MODEL_IDENTITY_CHANGED")
        self.assertEqual(client.observed, "gpt-6-luna-2026-12-01")
        self.assertEqual(len(opener.requests), 1)

    def test_credential_output_never_returned_or_attached_to_error(self):
        for secret in (SECRET, "ghp_abcdefghijklmnopqrstuv123456789"):
            value = envelope(output=[{"type": "message", "content": [{"type": "output_text", "text": secret}]}])
            client = Responses(approved=True, limits=LIMITS, opener=Opener([value]))
            with self.assertRaises(APIError) as caught:
                client(BODY)
            self.assertNotIn(secret, str(caught.exception) + json.dumps(caught.exception.evidence))
            self.assertTrue(caught.exception.evidence["usage_known"])


if __name__ == "__main__":
    unittest.main()
