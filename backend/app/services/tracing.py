"""OpenTelemetry spans -> Cloud Trace (TRACING_ENABLED=true). No-op otherwise, so tests and local runs stay light.

Spans: one per live tool call (tool.<name>), per analyst request (analyst.ask) and per analyst SQL (analyst.run_sql),
with latency and key attributes, so a slow turn can be broken down in Cloud Trace.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Iterator
from typing import Any

from app.config import get_settings

log = logging.getLogger("munshi.tracing")
_tracer: Any = None
_init = False


def _get_tracer() -> Any:
    global _tracer, _init
    if _init:
        return _tracer
    _init = True
    if not get_settings().tracing_enabled:
        return None
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": "munshi"}))
        provider.add_span_processor(BatchSpanProcessor(
            CloudTraceSpanExporter(project_id=get_settings().google_cloud_project)))
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer("munshi")
    except Exception as e:  # pragma: no cover
        log.warning("tracing disabled: %s", e)
    return _tracer


@contextlib.contextmanager
def span(name: str, attrs: dict[str, Any] | None = None) -> Iterator[Any]:
    tracer = _get_tracer()
    if tracer is None:
        yield None
        return
    with tracer.start_as_current_span(name) as sp:
        for k, v in (attrs or {}).items():
            sp.set_attribute(k, v if isinstance(v, (str, int, float, bool)) else str(v))
        yield sp
