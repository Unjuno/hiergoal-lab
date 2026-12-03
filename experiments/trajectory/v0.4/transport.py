"""Bounded direct Responses transport; no connection test, retry, SDK, or fallback.

This module does not read credentials or open a connection at import time.  Only
an explicitly constructed, approved Responses instance can submit a request.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.request

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from hiergoal.study_api import (  # noqa: E402
    NoRedirect, TransportError, _http_error_evidence, _safe_identifier,
)

ENDPOINT = "https://api.openai.com/v1/responses"
MODEL = "gpt-6-luna"
MAX_RESPONSE_BYTES = 2_000_000
_CREDENTIAL = re.compile(r"(?i)\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{12,})")


class APIError(RuntimeError):
    """One attempted request failed; evidence is safe to persist publicly."""

    def __init__(self, code: str, *, evidence: dict):
        super().__init__(code)
        self.evidence = evidence


def _integer(value, minimum=0):
    return type(value) is int and value >= minimum


class Responses:
    def __init__(self, *, approved=False, limits: dict, expected_model=None, opener=None):
        if not approved:
            raise ValueError("Explicit --approve-paid-api is required")
        if (limits.get("endpoint") != ENDPOINT or limits.get("model") != MODEL
                or limits.get("reasoning") != "low"):
            raise ValueError("Only the frozen direct Luna/low endpoint is supported")
        if (not _integer(limits.get("max_output_tokens"), 1)
                or not _integer(limits.get("max_request_bytes"), 1)
                or not _integer(limits.get("request_timeout_seconds"), 1)):
            raise ValueError("Invalid transport limits")
        if expected_model is not None and not self._model_matches(expected_model):
            raise ValueError("Invalid expected observed model")
        key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not key:
            raise ValueError("OPENAI_API_KEY is required for live execution")
        if os.environ.get("OPENAI_BASE_URL", "").rstrip("/") not in (
                "", "https://api.openai.com/v1"):
            raise ValueError("Custom API endpoints are not supported")
        self.limits = dict(limits)
        self._key = key
        self._opener = opener if opener is not None else urllib.request.build_opener(NoRedirect())
        self.observed = expected_model

    @staticmethod
    def _model_matches(model):
        return (isinstance(model, str) and len(model) <= 160
                and (model == MODEL or model.startswith(MODEL + "-"))
                and re.fullmatch(r"[A-Za-z0-9_.-]+", model) is not None)

    def _wire(self, body):
        fields = {"model", "store", "reasoning", "max_output_tokens", "instructions", "input", "text"}
        if not isinstance(body, dict) or set(body) != fields:
            raise ValueError("Unexpected frozen request fields")
        if (body["model"] != MODEL or body["store"] is not False
                or body["reasoning"] != {"effort": "low"}
                or body["text"] != {"format": {"type": "json_object"}}
                or not _integer(body["max_output_tokens"], 1)
                or body["max_output_tokens"] > self.limits["max_output_tokens"]
                or not isinstance(body["instructions"], str)
                or not isinstance(body["input"], str)
                or "JSON" not in (body["instructions"] + body["input"]).upper()):
            raise ValueError("Request violates the frozen transport contract")
        raw = json.dumps(body, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(raw) > self.limits["max_request_bytes"]:
            raise ValueError("Request exceeds the frozen byte bound")
        if self._key.encode("utf-8") in raw:
            raise ValueError("Credential-like material in request")
        return raw

    def __call__(self, body):
        wire = self._wire(body)
        request = urllib.request.Request(
            ENDPOINT, data=wire,
            headers={"Authorization": "Bearer " + self._key,
                     "Content-Type": "application/json"}, method="POST")
        started = time.monotonic()
        known_usage = {}

        def failure(code, details=None):
            return APIError(code, evidence={
                "kind": code, "request_attempted": True,
                "elapsed_seconds": max(0.0, time.monotonic() - started),
                "usage_known": bool(known_usage), **known_usage, **(details or {}),
            })

        try:
            with self._opener.open(request, timeout=self.limits["request_timeout_seconds"]) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if not isinstance(raw, bytes) or len(raw) > MAX_RESPONSE_BYTES:
                raise failure("RESPONSE_SIZE_OR_TYPE")
            value = json.loads(raw)
        except urllib.error.HTTPError as exc:
            raise failure("HTTP_ERROR", _http_error_evidence(exc, secret=self._key)) from None
        except APIError:
            raise
        except TransportError:
            raise failure("REDIRECT_REJECTED") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError, RecursionError):
            raise failure("TRANSPORT_OR_JSON_ERROR") from None

        if not isinstance(value, dict):
            raise failure("INVALID_RESPONSE_ENVELOPE")
        usage = value.get("usage")
        if (not isinstance(usage, dict) or not _integer(usage.get("input_tokens"), 1)
                or not _integer(usage.get("output_tokens"))):
            raise failure("INVALID_USAGE")
        known_usage = {"input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"]}
        model = value.get("model")
        if (not self._model_matches(model) or self._key in model
                or (self.observed is not None and model != self.observed)):
            raise failure("MODEL_IDENTITY_CHANGED")
        response_id = _safe_identifier(value.get("id"), secret=self._key)
        if response_id is None:
            raise failure("INVALID_RESPONSE_ID")
        status = value.get("status")
        if status not in ("completed", "incomplete"):
            raise failure("INVALID_RESPONSE_STATUS")
        output = value.get("output")
        if not isinstance(output, list):
            raise failure("INVALID_OUTPUT_ENVELOPE")
        parts = []
        for item in output:
            if not isinstance(item, dict):
                raise failure("INVALID_OUTPUT_ENVELOPE")
            if item.get("type") != "message":
                continue
            contents = item.get("content")
            if not isinstance(contents, list):
                raise failure("INVALID_OUTPUT_ENVELOPE")
            for content in contents:
                if not isinstance(content, dict):
                    raise failure("INVALID_OUTPUT_ENVELOPE")
                if content.get("type") == "output_text":
                    if not isinstance(content.get("text"), str):
                        raise failure("INVALID_OUTPUT_ENVELOPE")
                    parts.append(content["text"])
        text = "".join(parts)
        if self._key in text or _CREDENTIAL.search(text):
            raise failure("CREDENTIAL_LIKE_OUTPUT")
        self.observed = model
        return {"response_id": response_id, "model": model, "status": status,
                **known_usage, "text": text,
                "elapsed_seconds": max(0.0, time.monotonic() - started)}
