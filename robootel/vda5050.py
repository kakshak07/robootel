"""Produce capture envelopes from a VDA 5050 state subscription and authority hook."""

from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Optional

from .adapters import CAPTURE_VERSION, VDA_PROTOCOLS, check_vda_state, text, unix_ns
from .model import EventRef, Outcome, nonempty, require


_UTC_STAMP = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?Z")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _snapshot_time(value: str) -> int:
    match = _UTC_STAMP.fullmatch(value)
    require(match is not None, "Expected a VDA state timestamp in UTC with a Z suffix")
    seconds = datetime.fromisoformat(match[1]).replace(tzinfo=timezone.utc) - _EPOCH
    return unix_ns((seconds.days * 86_400 + seconds.seconds) * 1_000_000_000
                   + int((match[2] or "").ljust(9, "0")), "VDA snapshot timestamp")


class VdaCapture:
    """Bind one configured VDA robot and protocol version to an external inventory."""

    def __init__(self, *, fleet: str, robot: str, protocol_version: str) -> None:
        self.fleet = nonempty(fleet, "fleet")
        self.robot = nonempty(robot, "robot")
        require(protocol_version in VDA_PROTOCOLS, "Unsupported VDA 5050 protocol version")
        self.protocol_version = protocol_version

    def state(self, *, topic: str, payload: dict, producer: str, execution_id: str,
              received_ns: int) -> dict:
        """Record a snapshot. The inventory resolves its order to an execution."""
        require(isinstance(payload, dict), "VDA 5050 state payload must be an object")
        check_vda_state({"topic": topic, "payload": payload}, self.protocol_version, True)
        _, _, manufacturer, serial_number, _ = topic.split("/")
        require(text(payload, "manufacturer") == manufacturer and text(payload, "serialNumber") == serial_number,
                "VDA robot identity in the payload disagrees with the topic")
        header = payload.get("headerId")
        require(type(header) is int and 0 <= header < 2**32, "Invalid VDA state headerId")
        published_ns = _snapshot_time(text(payload, "timestamp"))
        filtered = {
            "version": self.protocol_version,
            "orderId": text(payload, "orderId"),
            "errors": self._error_codes(payload.get("errors", [])),
        }
        # The native message fingerprint identifies the publication, independent of receipt or MQTT QoS.
        native_key = json.dumps([topic, header, published_ns, payload], sort_keys=True,
                                ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        return {"kind": "mqtt.state", "id": hashlib.sha256(native_key.encode()).hexdigest(),
                "robot": self.robot, "producer": nonempty(producer, "producer"),
                "execution_id": nonempty(execution_id, "execution ID"),
                "topic": topic, "source_ns": str(published_ns),
                "observed_ns": str(unix_ns(received_ns, "received_ns")), "payload": filtered}

    @staticmethod
    def _error_codes(errors):
        require(isinstance(errors, list), "VDA state errors must be an array")
        result = []
        for error in errors:
            require(isinstance(error, dict), "VDA state error must be an object")
            result.append({"errorType": text(error, "errorType")})
        return result

    def _authority(self, kind, execution_id, ref, timestamp_ns, payload):
        return {"kind": kind, "id": ref.event_id, "producer": ref.producer_id,
                "robot": self.robot, "execution_id": nonempty(execution_id, "execution ID"),
                "source_ns": str(unix_ns(timestamp_ns, "timestamp_ns")), "payload": payload}

    def started(self, execution_id: str, ref: EventRef, timestamp_ns: int) -> dict:
        """Record an active transition known to the fleet controller."""
        return self._authority("controller.started", execution_id, ref, timestamp_ns, {})

    def resolved(self, execution_id: str, ref: EventRef, timestamp_ns: int, outcome: Outcome,
                 *, primary_fault: Optional[EventRef] = None) -> dict:
        """Record the fleet controller's confirmed decision independently of MQTT."""
        outcome = Outcome(outcome)
        record = self._authority("controller.resolved", execution_id, ref, timestamp_ns,
                                 {"outcome": outcome.value})
        if primary_fault is not None:
            require(outcome in {Outcome.FAILED, Outcome.TIMED_OUT}, "Primary fault requires a failure or timeout")
            record["primary_fault"] = {"producer": primary_fault.producer_id, "id": primary_fault.event_id}
        return record

    def fault(self, execution_id: str, ref: EventRef, timestamp_ns: int, *, component: str, code: str) -> dict:
        """Record an authoritative fault occurrence, rather than an active-error snapshot."""
        return self._authority("controller.fault", execution_id, ref, timestamp_ns,
                               {"component": nonempty(component, "component"), "errorType": nonempty(code, "code")})

    def envelope(self, records) -> dict:
        return {"capture_version": CAPTURE_VERSION, "source": "vda5050", "fleet": self.fleet,
                "protocol_version": self.protocol_version, "records": list(records)}
