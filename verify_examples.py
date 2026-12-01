"""Query the example OTLP log batches using the same rules for both stacks."""

import json
import math
import sqlite3
from pathlib import Path


OUTCOMES = {"succeeded", "failed", "timed_out", "canceled", "unknown"}
FAILURES = {"failed", "timed_out"}
COMPLETED = "robot.mission.completed"
FAULT = "robot.fault.raised"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def attribute_map(items):
    attributes = {}
    for item in items:
        key = item["key"]
        require(key not in attributes, f"Duplicate attribute {key}")
        attributes[key] = item["value"]
    return attributes


def string_attribute(attributes, key):
    value = attributes.get(key, {}).get("stringValue")
    require(isinstance(value, str) and value.strip(), f"Missing or invalid {key}")
    return value


def read_events(paths):
    seen = {}
    completions = set()
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        for resource in payload["resourceLogs"]:
            service = attribute_map(resource["resource"]["attributes"])
            string_attribute(service, "service.name")
            for scope in resource["scopeLogs"]:
                for record in scope["logRecords"]:
                    name = record.get("eventName")
                    if name not in {COMPLETED, FAULT}:
                        continue
                    attributes = attribute_map(record["attributes"])
                    fleet, robot, execution, event_id = (
                        string_attribute(attributes, key)
                        for key in ("robot.fleet.id", "robot.id",
                                    "robot.mission.execution.id", "robot.event.id")
                    )
                    timestamp = int(record["timeUnixNano"])
                    require(0 < timestamp < 2**64, f"Invalid timestamp for {event_id}")
                    trace_id = record.get("traceId", "").lower()
                    span_id = record.get("spanId", "").lower()
                    require(not span_id or trace_id, f"Missing trace ID for {event_id}")
                    key = (fleet, robot, event_id)
                    content = (name, timestamp, attributes, trace_id, span_id)
                    if key in seen:
                        require(seen[key] == content, f"Conflicting copies of {key}")
                        continue
                    seen[key] = content

                    outcome = cause = component = code = None
                    if name == COMPLETED:
                        mission = (fleet, robot, execution)
                        require(mission not in completions, f"Multiple completions for {mission}")
                        completions.add(mission)
                        outcome = string_attribute(attributes, "robot.mission.outcome")
                        require(outcome in OUTCOMES, f"Invalid outcome {outcome}")
                        if "robot.mission.cause_event.id" in attributes:
                            require(outcome in FAILURES, f"Unexpected cause on outcome {outcome}")
                            cause = string_attribute(attributes, "robot.mission.cause_event.id")
                        if "robot.mission.duration" in attributes:
                            duration = attributes["robot.mission.duration"].get("doubleValue")
                            require(type(duration) in (int, float) and math.isfinite(duration)
                                    and duration >= 0, f"Invalid duration for {mission}")
                    else:
                        component = string_attribute(attributes, "robot.component.name")
                        code = string_attribute(attributes, "robot.fault.code")
                    yield (fleet, robot, execution, event_id, outcome, cause, component, code)


def query(paths):
    with sqlite3.connect(":memory:") as db:
        db.execute("""
            CREATE TABLE events (
                fleet TEXT, robot TEXT, execution TEXT, event_id TEXT,
                outcome TEXT, cause TEXT, component TEXT, code TEXT,
                PRIMARY KEY (fleet, robot, event_id)
            )
        """)
        db.executemany("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)", read_events(paths))
        totals = db.execute("""
            SELECT COUNT(*), COUNT(CASE WHEN outcome IN ('failed', 'timed_out') THEN 1 END),
                   COUNT(CASE WHEN outcome = 'unknown' THEN 1 END)
            FROM events WHERE outcome IS NOT NULL
        """).fetchone()
        faults = db.execute("""
            SELECT mission.fleet, mission.robot, mission.execution, mission.outcome,
                   fault.component, fault.code
            FROM events AS mission
            LEFT JOIN events AS fault ON fault.fleet = mission.fleet
                AND fault.robot = mission.robot AND fault.execution = mission.execution
                AND fault.event_id = mission.cause AND fault.component IS NOT NULL
            WHERE mission.outcome IN ('failed', 'timed_out')
            ORDER BY mission.fleet, mission.robot, mission.execution
        """).fetchall()
    return totals, faults


def main():
    examples = Path(__file__).with_name("examples")
    totals, faults = query([examples / "ros2.json", examples / "vda5050.json"])
    require(totals == (6, 2, 1), f"Unexpected mission totals: {totals}")
    require(faults == [
        ("ros2-demo", "amr-01", "a4ed1219-458a-4842-85aa-e94920543001",
         "failed", "navigation", "path_blocked"),
        ("vda-demo", "amr-01", "order-431/run-1", "timed_out", "drive", "drive_timeout"),
    ], f"Unexpected primary faults: {faults}")
    total, failed, unknown = totals
    print(f"{total} completed, {failed} failed or timed out, {unknown} unknown")
    print(f"Failure rate: {failed / (total - unknown):.0%} among known outcomes")
    for fleet, robot, execution, outcome, component, code in faults:
        print(f"{fleet}/{robot} {execution}: {outcome} · {component}/{code}")


if __name__ == "__main__":
    main()
