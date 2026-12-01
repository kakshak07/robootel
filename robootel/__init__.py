"""Build, export, and correlate vendor-neutral robotics observations."""

from ._version import __version__
from .adapters import normalize_capture
from .model import Event, EventRef, Execution, Observation, Outcome, TraceContext, load_registry
from .otlp import ExportError, ExportResult, HttpExporter, decode_logs, encode_logs
from .query import incident_report

__all__ = [
    "Event", "EventRef", "Execution", "ExportError", "ExportResult", "HttpExporter",
    "Observation", "Outcome", "TraceContext", "__version__", "decode_logs", "encode_logs",
    "incident_report", "load_registry", "normalize_capture",
]
