"""OTLP/HTTP JSON encoding, decoding, and synchronous export."""

from dataclasses import dataclass
import json
from typing import Iterable, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ._version import __version__
from .model import Attributes, EVENT_NAMES, Event, Scalar, TraceContext, nonempty, require, validate_scalar


def _attributes(fields: Attributes) -> list[dict]:
    values = []
    kinds = {str: "stringValue", bool: "boolValue", int: "intValue", float: "doubleValue"}
    for key, value in fields.items():
        nonempty(key, "attribute key")
        validate_scalar(value)
        values.append({"key": key, "value": {kinds[type(value)]: str(value) if type(value) is int else value}})
    return values


def encode_logs(events: Iterable[Event], *, service_name: str,
                resource_attributes: Optional[Attributes] = None) -> dict:
    """Create an OTLP ExportLogsServiceRequest for one emitting service."""
    nonempty(service_name, "service.name")
    resource = dict(resource_attributes or {})
    require("service.name" not in resource, "Supply service.name as service_name")
    records = []
    for event in events:
        record = {"eventName": event.name, "body": {"stringValue": event.name},
                  "timeUnixNano": str(event.timestamp), "attributes": _attributes(event.attributes)}
        if event.observed is not None:
            record["observedTimeUnixNano"] = str(event.observed)
        if event.trace is not None:
            record.update(traceId=event.trace.trace_id, spanId=event.trace.span_id, flags=event.trace.flags)
        records.append(record)
    if not records:
        return {"resourceLogs": []}
    return {"resourceLogs": [{
        "resource": {"attributes": _attributes({"service.name": service_name, **resource})},
        "scopeLogs": [{"scope": {"name": "robootel", "version": __version__}, "logRecords": records}],
    }]}


def _integer(value) -> int:
    require(type(value) is int or (type(value) is str and value.removeprefix("-").isascii()
                                   and value.removeprefix("-").isdigit()), "Expected an integer")
    return int(value)


def _read_attributes(items) -> dict[str, Scalar]:
    fields = {}
    expected = {"stringValue": (str,), "boolValue": (bool,), "doubleValue": (float, int)}
    for item in items:
        key = item["key"]
        nonempty(key, "attribute key")
        require(key not in fields, f"Duplicate attribute {key}")
        value = item["value"]
        require(isinstance(value, dict) and len(value) == 1, f"Invalid OTLP value for {key}")
        kind, raw = next(iter(value.items()))
        if kind == "intValue":
            decoded = _integer(raw)
        else:
            require(type(raw) in expected.get(kind, ()), f"Unsupported OTLP value for {key}")
            decoded = float(raw) if kind == "doubleValue" else raw
        fields[key] = decoded
    return fields


def decode_logs(payload: Mapping) -> list[Event]:
    """Decode supported robotics events from OTLP JSON and skip unrelated events."""
    events = []
    for resource in payload.get("resourceLogs", []):
        for scope in resource.get("scopeLogs", []):
            for record in scope.get("logRecords", []):
                name = record.get("eventName")
                if not isinstance(name, str) or name not in EVENT_NAMES:
                    continue
                timestamp = _integer(record.get("timeUnixNano"))
                observed = _integer(record.get("observedTimeUnixNano", 0)) or None
                trace = None
                if record.get("traceId") or record.get("spanId"):
                    flags = _integer(record.get("flags", 0))
                    require(0 <= flags < 2**32, "Invalid OTLP log flags")
                    trace = TraceContext(record.get("traceId", ""), record.get("spanId", ""),
                                         flags & 255)
                events.append(Event(name, timestamp, observed, _read_attributes(record.get("attributes", [])), trace))
    return events


class ExportError(OSError):
    """The Collector did not acknowledge the request."""

    def __init__(self, message: str, *, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = status is None or status in {429, 502, 503, 504}


@dataclass(frozen=True)
class ExportResult:
    """Collector acknowledgement for a single hop. Retry whole requests only on retryable errors."""

    rejected_records: int = 0
    warning: str = ""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HttpExporter:
    """Send a batch of robots' logs to an explicit OTLP/HTTP logs endpoint."""

    def __init__(self, endpoint: str, *, headers: Optional[Mapping[str, str]] = None,
                 timeout: float = 5.0) -> None:
        parsed = urlsplit(endpoint)
        require(parsed.scheme in {"http", "https"} and bool(parsed.hostname) and not parsed.username
                and parsed.password is None and not parsed.fragment and not parsed.query
                and bool(parsed.path.strip("/")), "Expected a complete HTTP(S) logs endpoint")
        require(type(timeout) in (int, float) and 0 < timeout < float("inf"), "Invalid HTTP timeout")
        self._endpoint = endpoint
        self._headers = {**{k: v for k, v in (headers or {}).items()
                            if k.lower() not in {"content-type", "accept"}},
                         "Content-Type": "application/json", "Accept": "application/json"}
        self._timeout = timeout
        self._opener = build_opener(_NoRedirect())

    def export(self, events: Iterable[Event], *, service_name: str,
               resource_attributes: Optional[Attributes] = None) -> ExportResult:
        payload = encode_logs(events, service_name=service_name, resource_attributes=resource_attributes)
        if not payload["resourceLogs"]:
            return ExportResult()
        request = Request(self._endpoint, data=json.dumps(payload, allow_nan=False).encode("utf-8"),
                          headers=self._headers, method="POST")
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                body = response.read(1_048_577)
                status = response.status
        except HTTPError as error:
            error.close()
            raise ExportError(f"OTLP HTTP request failed with status {error.code}", status=error.code) from error
        except (URLError, OSError) as error:
            raise ExportError(f"OTLP transport error: {error}") from error
        if status != 200:
            raise ExportError(f"Expected OTLP HTTP 200, received {status}", status=status)
        try:
            require(len(body) <= 1_048_576, "OTLP response exceeds 1 MiB")
            message = json.loads(body or b"{}")
            require(isinstance(message, dict), "Invalid OTLP response")
            partial = message.get("partialSuccess", {})
            require(isinstance(partial, dict), "Invalid OTLP partial success")
            rejected = _integer(partial.get("rejectedLogRecords", 0))
            warning = partial.get("errorMessage", "")
            require(rejected >= 0 and isinstance(warning, str), "Invalid OTLP acknowledgement")
        except (ValueError, UnicodeError) as error:
            raise ExportError("Invalid OTLP HTTP 200 acknowledgement", status=status) from error
        return ExportResult(rejected, warning)
