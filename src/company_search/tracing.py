"""Sends each model call to Langfuse as one trace: tokens, cost and time, never any text. Does nothing without its keys."""

import base64
import json
import logging
import os
import secrets
from datetime import datetime, timedelta
from http.client import HTTPException
from urllib.request import Request, urlopen

from company_search.settings import setting

log = logging.getLogger(__name__)

# shortcut: a trace is sent before the visitor gets their answer, move it out of the request if it slows the live site.
TRACE_TIMEOUT_SECONDS = 3


class Tracer:
    def __init__(self) -> None:
        self._on = bool(os.environ.get("LANGFUSE_PUBLIC_KEY"))
        if self._on:
            # Read once, so that half-set keys stop the start and not a paid call.
            self._url = f"{setting('LANGFUSE_BASE_URL').rstrip('/')}/api/public/otel/v1/traces"
            keys = f"{setting('LANGFUSE_PUBLIC_KEY')}:{setting('LANGFUSE_SECRET_KEY')}"
            self._login = f"Basic {base64.b64encode(keys.encode()).decode()}"

    def trace(
        self,
        *,
        model: str,
        request_hash: str,
        started_at: datetime,
        latency_seconds: float,
        input_tokens: int,
        output_tokens: int,
        cost: str,
    ) -> None:
        """A failed send loses this trace, never the call."""
        if not self._on:
            return
        attributes = {
            "langfuse.observation.type": "generation",
            "langfuse.observation.model.name": model,
            "langfuse.observation.usage_details": json.dumps({"input": input_tokens, "output": output_tokens}),
            # What was really paid: Langfuse's own cost comes from its price list, not from ours.
            "langfuse.observation.metadata.cost": cost,
            "langfuse.observation.metadata.request_hash": request_hash,
        }
        span = {
            "traceId": secrets.token_hex(16),
            "spanId": secrets.token_hex(8),
            "name": "model call",
            "kind": 3,  # OpenTelemetry's "client": a call to another service
            "startTimeUnixNano": _nanoseconds(started_at),
            "endTimeUnixNano": _nanoseconds(started_at + timedelta(seconds=latency_seconds)),
            "attributes": [{"key": key, "value": {"stringValue": value}} for key, value in attributes.items()],
        }
        body = json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}).encode()
        # Without the version a trace can take 10 minutes to show up.
        headers = {
            "Content-Type": "application/json",
            "Authorization": self._login,
            "x-langfuse-ingestion-version": "4",
        }
        try:
            with urlopen(Request(self._url, body, headers), timeout=TRACE_TIMEOUT_SECONDS):
                pass
        except (OSError, HTTPException, ValueError) as error:
            # ValueError: `LANGFUSE_BASE_URL` is not an address.
            log.warning("Trace lost for %s %s: %r", model, request_hash, error)


def _nanoseconds(moment: datetime) -> str:
    return str(int(moment.timestamp() * 1_000_000) * 1000)
