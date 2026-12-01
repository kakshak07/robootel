"""Versioned capture-envelope adapters for ROS 2 and VDA 5050."""

from .model import (
    CAUSE_ID, CAUSE_PRODUCER, COMPLETED, Event, EXECUTION, EVENT_ID,
    FAILURES, FAULT_OBSERVED, OBSERVED, OUTCOME, OUTCOMES,
    PRODUCER, RAISED, STARTED, require,
)


def text(fields, key):
    value = fields.get(key)
    require(isinstance(value, str) and bool(value.strip()), f"Missing or invalid {key}")
    return value


def make_event(name, entry, base_ns, fleet, robot, execution, producer, fields=None,
               *, observation=False, event_id=None):
    occurred = entry.get("source_ms")
    observed = entry.get("observed_ms", occurred)
    offset = observed if observation else occurred
    for value in (offset, observed):
        require(type(value) is int and 0 <= base_ns + value * 1_000_000 < 2**64,
                "Expected a valid millisecond offset for the event clock")
    require(base_ns + offset * 1_000_000 > 0, "Event time must be after the Unix epoch")
    attrs = {
        "robot.fleet.id": fleet,
        "robot.id": robot,
        EXECUTION: execution,
        PRODUCER: producer,
        EVENT_ID: event_id or text(entry, "id"),
        **(fields or {}),
    }
    return Event(name, base_ns + offset * 1_000_000, base_ns + observed * 1_000_000, attrs)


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
    if kind == "goal.executing":
        yield make_event(STARTED, *common, "ros2.action", {"ros.action.goal_id": goal})
    elif kind == "goal.result":
        statuses = {4: "succeeded", 5: "canceled", 6: "failed"}
        status = payload["status"]
        require(type(status) is int and status in statuses, f"Unsupported ROS result status {status!r}")
        if entry.get("source_ms") is None:
            yield make_event(OBSERVED, *common, "ros2.action", {
                "ros.action.goal_id": goal, "robot.evidence.reason": "terminal_time_unavailable",
                "ros.action.result_status": str(status),
            }, observation=True)
            return
        outcome = statuses[status]
        if outcome == "failed" and entry.get("termination_reason") == "deadline":
            outcome = "timed_out"
        fields = completion_fields(outcome, entry)
        fields["ros.action.goal_id"] = goal
        if "error_code" in payload.get("result", {}):
            fields["ros.action.error_code"] = str(payload["result"]["error_code"])
        fields["ros.action.result_status"] = str(status)
        yield make_event(COMPLETED, *common, "ros2.action", fields)
    elif kind == "goal.cancel_requested":
        yield make_event(OBSERVED, *common, "ros2.action", {
            "ros.action.goal_id": goal, "robot.evidence.reason": "cancel_requested",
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
        yield make_event(OBSERVED, *common, "vda.mqtt", {
            "robot.evidence.reason": "state_snapshot",
            "vda.order.id": text(payload, "orderId"),
        }, observation=True)
        for index, error in enumerate(payload.get("errors", [])):
            yield make_event(FAULT_OBSERVED, *common, "vda.mqtt", {
                "robot.fault.code": text(error, "errorType"),
                "robot.evidence.reason": "state_snapshot",
            }, observation=True, event_id=f"{text(entry, 'id')}:error:{index}")
    else:
        raise ValueError(f"Unsupported VDA replay record {kind!r}")


def normalize_capture(capture: dict, base_ns: int) -> list[Event]:
    """Map a replay/capture envelope using the ROS 2 or VDA 5050 adapter."""
    adapters = {"ros2": _ros2, "vda5050": _vda5050}
    source = text(capture, "source")
    require(source in adapters, f"Unsupported source {source!r}")
    fleet = text(capture, "fleet")
    return [event for entry in capture["records"] for event in adapters[source](entry, base_ns, fleet)]
