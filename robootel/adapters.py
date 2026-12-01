"""Versioned capture-envelope adapters for ROS 2 and VDA 5050."""

from typing import Optional

from .model import (
    CAUSE_ID, CAUSE_PRODUCER, COMPLETED, Event, EXECUTION, EVENT_ID,
    FAILURES, FAULT_OBSERVED, OBSERVED, OUTCOME, OUTCOMES,
    PRODUCER, RAISED, STARTED, require,
)

CAPTURE_VERSION = 1
VDA_PROTOCOLS = {"2.1.0", "3.0.0"}


def text(fields, key):
    value = fields.get(key)
    require(isinstance(value, str) and bool(value.strip()), f"Missing or invalid {key}")
    return value


def unix_ns(value, field):
    if type(value) is str:
        require(value.isascii() and value.isdecimal() and len(value) <= 20, f"Invalid {field}")
        value = int(value)
    require(type(value) is int and 0 < value < 2**64, f"Invalid {field}")
    return value


def record_time(entry, prefix, base_ns):
    absolute = entry.get(f"{prefix}_ns")
    offset = entry.get(f"{prefix}_ms")
    require(absolute is None or offset is None, f"Specify only one of {prefix}_ns and {prefix}_ms")
    if absolute is not None:
        return unix_ns(absolute, f"{prefix}_ns")
    if offset is None:
        return None
    require(type(offset) is int, f"Expected a valid millisecond offset for {prefix}_ms")
    require(base_ns is not None, f"{prefix}_ms needs base_time_ns in the capture or --base-ns")
    return unix_ns(base_ns + offset * 1_000_000, f"{prefix}_ms relative timestamp")


def make_event(name, entry, base_ns, fleet, robot, execution, producer, fields=None,
               *, observation=False, event_id=None):
    occurred = record_time(entry, "source", base_ns)
    observed = record_time(entry, "observed", base_ns)
    if "observed_ns" not in entry and "observed_ms" not in entry:
        observed = occurred
    timestamp = observed if observation else occurred
    require(timestamp is not None, "Missing observation time" if observation else "Missing source time")
    attrs = {
        "robot.fleet.id": fleet,
        "robot.id": robot,
        EXECUTION: execution,
        PRODUCER: entry.get("producer", producer),
        EVENT_ID: event_id or text(entry, "id"),
        **(fields or {}),
    }
    return Event(name, timestamp, observed, attrs)


def completion_fields(outcome, entry):
    require(outcome in OUTCOMES, f"Unsupported completion outcome {outcome!r}")
    fields = {OUTCOME: outcome}
    if "primary_fault" in entry:
        require(outcome in FAILURES, "Only failed or timed-out executions can cite a primary fault")
        reference = entry["primary_fault"]
        fields[CAUSE_PRODUCER] = text(reference, "producer")
        fields[CAUSE_ID] = text(reference, "id")
    return fields


def _ros2(entry, base_ns, fleet):
    robot = text(entry, "robot")
    goal = text(entry, "goal_uuid")
    execution = entry.get("execution_id", goal)
    require(isinstance(execution, str) and bool(execution.strip()), "Invalid ROS execution ID")
    payload = entry["payload"]
    common = (entry, base_ns, fleet, robot, execution)
    kind = text(entry, "kind")
    source_fields = {"ros.action.goal_id": goal}
    if "action_name" in entry:
        source_fields["ros.action.name"] = text(entry, "action_name")
    if kind == "goal.executing":
        yield make_event(STARTED, *common, "ros2.action", source_fields)
    elif kind == "goal.result":
        statuses = {4: "succeeded", 5: "canceled", 6: "failed"}
        status = payload["status"]
        require(type(status) is int and status in statuses, f"Unsupported ROS result status {status!r}")
        if entry.get("source_ms") is None and entry.get("source_ns") is None:
            yield make_event(OBSERVED, *common, "ros2.action", {
                **source_fields, "robot.evidence.reason": "terminal_time_unavailable",
                "ros.action.result_status": str(status),
            }, observation=True)
            return
        outcome = statuses[status]
        if outcome == "failed" and entry.get("termination_reason") == "deadline":
            outcome = "timed_out"
        fields = completion_fields(outcome, entry)
        fields.update(source_fields)
        if "error_code" in payload.get("result", {}):
            fields["ros.action.error_code"] = str(payload["result"]["error_code"])
        fields["ros.action.result_status"] = str(status)
        yield make_event(COMPLETED, *common, "ros2.action", fields)
    elif kind == "goal.cancel_requested":
        yield make_event(OBSERVED, *common, "ros2.action", {
            **source_fields, "robot.evidence.reason": "cancel_requested",
        })
    elif kind == "diagnostic":
        yield make_event(FAULT_OBSERVED, *common, "ros2.diagnostic", {
            "robot.component.name": text(payload, "name"),
            "robot.fault.code": text(entry, "native_code"),
            "robot.evidence.reason": "diagnostic_snapshot",
        }, observation=True)
    else:
        raise ValueError(f"Unsupported ROS replay record {kind!r}")


def _vda5050(entry, base_ns, fleet):
    payload = entry["payload"]
    # Inventory and controller correlation supply these two subject fields.
    common = (entry, base_ns, fleet, text(entry, "robot"), text(entry, "execution_id"))
    kind = text(entry, "kind")
    if kind == "controller.started":
        yield make_event(STARTED, *common, "vda.controller")
    elif kind == "controller.resolved":
        fields = completion_fields(text(payload, "outcome"), entry)
        yield make_event(COMPLETED, *common, "vda.controller", fields)
    elif kind == "controller.fault":
        yield make_event(RAISED, *common, "vda.fault", {
            "robot.component.name": text(payload, "component"),
            "robot.fault.code": text(payload, "errorType"),
        })
    elif kind == "mqtt.state":
        receipt_only = entry.get("source_ns") is None and entry.get("source_ms") is None
        yield make_event(OBSERVED, *common, "vda.mqtt", {
            "robot.evidence.reason": "state_snapshot",
            "vda.order.id": text(payload, "orderId"),
        }, observation=receipt_only)
        errors = payload.get("errors", [])
        require(isinstance(errors, list), "mqtt.state errors must be an array")
        for index, error in enumerate(errors):
            require(isinstance(error, dict), f"mqtt.state errors[{index}] must be an object")
            yield make_event(FAULT_OBSERVED, *common, "vda.mqtt", {
                "robot.fault.code": text(error, "errorType"),
                "robot.evidence.reason": "state_snapshot",
            }, observation=receipt_only, event_id=f"{text(entry, 'id')}:error:{index}")
    else:
        raise ValueError(f"Unsupported VDA replay record {kind!r}")


def check_vda_state(entry, protocol_version, versioned):
    payload = entry["payload"]
    if versioned or "version" in payload:
        version = text(payload, "version")
        require(version in VDA_PROTOCOLS, f"Unsupported VDA 5050 payload version {version!r}")
        require(protocol_version is None or version == protocol_version,
                f"VDA 5050 payload version {version!r} differs from protocol_version {protocol_version!r}")
    else:
        version = protocol_version
    if "topic" in entry:
        topic = text(entry, "topic")
        parts = topic.split("/")
        require(len(parts) == 5 and all(parts) and parts[-1] == "state",
                "Expected a VDA 5050 state topic with five segments")
        require(version is not None and parts[1] == f"v{version.split('.')[0]}",
                f"VDA 5050 topic {topic!r} disagrees with the protocol major version")


def normalize_capture(capture: dict, base_ns: Optional[int] = None) -> list[Event]:
    """Map a capture using recorded absolute timestamps or a deterministic offset anchor."""
    require(isinstance(capture, dict), "Capture must be an object")
    versioned = "capture_version" in capture
    if versioned:
        version = capture["capture_version"]
        require(type(version) is int and version == CAPTURE_VERSION,
                f"Unsupported capture_version {version!r}; expected {CAPTURE_VERSION}")
    if base_ns is not None:
        base_ns = unix_ns(base_ns, "base_ns")
    if "base_time_ns" in capture:
        declared_base = unix_ns(capture["base_time_ns"], "base_time_ns")
        require(base_ns is None or base_ns == declared_base, "--base-ns disagrees with capture base_time_ns")
        base_ns = declared_base
    adapters = {"ros2": _ros2, "vda5050": _vda5050}
    source = text(capture, "source")
    require(source in adapters, f"Unsupported source {source!r}")
    fleet = text(capture, "fleet")
    protocol = None
    if source == "vda5050" and (versioned or "protocol_version" in capture):
        protocol = text(capture, "protocol_version")
        require(protocol in VDA_PROTOCOLS, f"Unsupported VDA 5050 protocol_version {protocol!r}; "
                "expected 2.1.0 or 3.0.0")
    records = capture.get("records")
    require(isinstance(records, list), "Capture records must be an array")
    events = []
    for index, entry in enumerate(records, 1):
        try:
            require(isinstance(entry, dict), "Expected a record object")
            kind = text(entry, "kind")
            require(isinstance(entry.get("payload"), dict), "Record payload must be an object")
            if source == "vda5050" and kind == "mqtt.state":
                check_vda_state(entry, protocol, versioned)
            events.extend(adapters[source](entry, base_ns, fleet))
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"Record {index}: {error}") from error
    return events
