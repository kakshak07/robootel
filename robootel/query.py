"""Backend-independent incident correlation and reporting."""

from collections import Counter, defaultdict
from typing import Iterable

from .model import (
    CAUSE_ID, CAUSE_PRODUCER, COMPLETED, Event, EXECUTION, EVENT_ID,
    FAILURES, FAULT_OBSERVED, OBSERVED, OUTCOME, OUTCOMES, PRODUCER,
    RAISED, STARTED, require,
)


def incident_report(events: Iterable[Event]) -> dict:
    """Build the same incident view from local events or records returned by a backend."""
    seen = {}
    by_mission = defaultdict(list)
    for event in events:
        attrs = event.attributes
        key = (attrs["robot.fleet.id"], attrs[PRODUCER], attrs[EVENT_ID])
        typed_attributes = {name: (type(value), value) for name, value in attrs.items()}
        facts = (event.name, event.timestamp, typed_attributes, event.trace)
        if key in seen:
            require(seen[key] == facts, f"Conflicting copies of {key}")
            continue
        seen[key] = facts
        by_mission[(attrs["robot.fleet.id"], attrs["robot.id"], attrs[EXECUTION])].append(event)

    counts = Counter()
    missions = []
    for (fleet, robot, execution), records in sorted(by_mission.items()):
        closes = [record for record in records if record.name == COMPLETED]
        require(len(closes) <= 1, f"Multiple terminal results for {fleet}/{robot}/{execution}")
        faults = {(record.attributes[PRODUCER], record.attributes[EVENT_ID]): {
            "producer": record.attributes[PRODUCER],
            "event_id": record.attributes[EVENT_ID],
            "code": record.attributes["robot.fault.code"],
            "component": record.attributes.get("robot.component.name"),
            "evidence": "raised" if record.name == RAISED else "observed",
        } for record in records if record.name in {RAISED, FAULT_OBSERVED}}
        cause_key = None
        status = "open" if any(record.name == STARTED for record in records) else "observed_only"
        if closes:
            close = closes[0].attributes
            status = close[OUTCOME]
            if CAUSE_ID in close:
                cause_key = (close[CAUSE_PRODUCER], close[CAUSE_ID])
        counts[status] += 1
        cause = None
        if cause_key:
            match = faults.get(cause_key)
            cause = {"producer": cause_key[0], "event_id": cause_key[1], "status": "pending"}
            if match and match["evidence"] == "raised":
                cause = {**match, "status": "confirmed"}
        supporting = [fault for key, fault in sorted(faults.items())
                      if cause is None or cause["status"] != "confirmed" or key != cause_key]
        notes = sorted({record.attributes["robot.evidence.reason"] for record in records
                        if record.name == OBSERVED})
        missions.append({
            "fleet": fleet, "robot": robot, "execution": execution, "status": status,
            "primary_fault": cause, "supporting_faults": supporting, "evidence_notes": notes,
        })
    known = sum(counts[outcome] for outcome in OUTCOMES - {"unknown"})
    failed = sum(counts[outcome] for outcome in FAILURES)
    return {"counts": dict(sorted(counts.items())),
            "failure_rate_known": failed / known if known else None,
            "missions": missions}
