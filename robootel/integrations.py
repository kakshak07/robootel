"""Integrate with an application-owned OpenTelemetry Python LoggerProvider."""

from .model import Event


def emit_to_logger(event: Event, logger) -> None:
    """Emit through an OTel logger, leaving processor and provider lifecycle to the app."""
    kwargs = {}
    if event.trace is not None:
        from opentelemetry.context import Context
        from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags, set_span_in_context

        span_context = SpanContext(int(event.trace.trace_id, 16), int(event.trace.span_id, 16),
                                   is_remote=True, trace_flags=TraceFlags(event.trace.flags))
        kwargs["context"] = set_span_in_context(NonRecordingSpan(span_context), Context())
    logger.emit(event_name=event.name, body=event.name, timestamp=event.timestamp,
                observed_timestamp=event.observed, attributes=dict(event.attributes), **kwargs)
