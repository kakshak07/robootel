"""Validated event values for the experimental mission profile."""

from dataclasses import dataclass
from enum import Enum
from importlib.resources import files
import json
import math
import re
from types import MappingProxyType
from typing import Mapping, Optional, Union


STARTED = "robot.mission.started"
COMPLETED = "robot.mission.completed"
OBSERVED = "robot.mission.observed"
RAISED = "robot.fault.raised"
FAULT_OBSERVED = "robot.fault.observed"
PRODUCER = "robot.producer.id"
EVENT_ID = "robot.event.id"
REPLAY_ID = "robot.replay.id"
EXECUTION = "robot.mission.execution.id"
OUTCOME = "robot.mission.outcome"
DURATION = "robot.mission.duration"
CAUSE_ID = "robot.mission.cause_event.id"
CAUSE_PRODUCER = "robot.mission.cause_producer.id"
EVIDENCE = "robot.evidence.reason"
COMPONENT = "robot.component.name"
FAULT_CODE = "robot.fault.code"
CATALOG = "robot.fault.catalog"

Scalar = Union[str, bool, int, float]
Attributes = Mapping[str, Scalar]


class Outcome(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"
    TIMED_OUT = "timed_out"
    UNKNOWN = "unknown"


OUTCOMES = frozenset(member.value for member in Outcome)
FAILURES = frozenset({Outcome.FAILED.value, Outcome.TIMED_OUT.value})


def load_registry() -> dict:
    """Return a fresh copy of the bundled conventions registry."""
    return json.loads(files("robootel").joinpath("registry.json").read_text(encoding="utf-8"))


_REGISTRY = load_registry()
EVENT_NAMES = frozenset(_REGISTRY["events"])
_EVENT_FIELDS = frozenset(key for fields in _REGISTRY["events"].values()
                          for group in ("required", "optional") for key in fields[group])


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def nonempty(value: str, field: str) -> str:
    require(isinstance(value, str) and bool(value.strip()), f"Missing or invalid {field}")
    return value


def validate_scalar(value: Scalar) -> None:
    value_type = type(value)
    if value_type in (str, bool):
        return
    if value_type is int and -(2**63) <= value < 2**63:
        return
    if value_type is float and math.isfinite(value):
        return
    raise ValueError("Expected a string, boolean, signed 64-bit integer, or finite float")


@dataclass(frozen=True)
class Execution:
    """An execution ID scoped to a fleet and robot in one telemetry environment."""

    fleet_id: str
    robot_id: str
    execution_id: str

    def __post_init__(self) -> None:
        nonempty(self.fleet_id, "fleet_id")
        nonempty(self.robot_id, "robot_id")
        nonempty(self.execution_id, "execution_id")


@dataclass(frozen=True)
class EventRef:
    """A stable producer-qualified ID, scoped to the same fleet as the execution."""

    producer_id: str
    event_id: str

    def __post_init__(self) -> None:
        nonempty(self.producer_id, PRODUCER)
        nonempty(self.event_id, EVENT_ID)


@dataclass(frozen=True)
class TraceContext:
    """Optional native OTel trace and span correlation fields."""

    trace_id: str
    span_id: str
    flags: int = 0

    def __post_init__(self) -> None:
        for field, width in (("trace_id", 32), ("span_id", 16)):
            value = getattr(self, field)
            require(isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]+", value) is not None
                    and len(value) == width and int(value, 16) != 0, f"Invalid {field}")
            object.__setattr__(self, field, value.lower())
        require(type(self.flags) is int and 0 <= self.flags <= 255, "Invalid trace flags")


@dataclass(frozen=True)
class Event:
    """An immutable robotics observation with timestamps in Unix nanoseconds."""

    name: str
    timestamp: int
    observed: Optional[int]
    attributes: Attributes
    trace: Optional[TraceContext] = None

    def __post_init__(self) -> None:
        require(isinstance(self.name, str) and self.name in EVENT_NAMES, f"Unknown event {self.name!r}")
        require(type(self.timestamp) is int and 0 < self.timestamp < 2**64, "Invalid occurrence timestamp")
        require(self.observed is None or (type(self.observed) is int and 0 < self.observed < 2**64),
                "Invalid observation timestamp")
        require(self.trace is None or isinstance(self.trace, TraceContext), "Invalid trace context")
        fields = dict(self.attributes)
        spec = _REGISTRY["events"][self.name]
        required = {**_REGISTRY["common_required"], **spec["required"]}
        optional = {**_REGISTRY["common_optional"], **spec["optional"]}
        for key in required:
            require(key in fields, f"Missing {key}")
        for key, value in fields.items():
            nonempty(key, "attribute key")
            validate_scalar(value)
            kind = required.get(key, optional.get(key))
            require(key not in _EVENT_FIELDS or kind is not None, f"{key} is invalid on {self.name}")
            if kind == "string":
                nonempty(value, key)
            elif kind == "nonnegative_seconds":
                require(type(value) in (float, int) and value >= 0, f"Invalid {key}")
        if self.name == COMPLETED:
            require(fields[OUTCOME] in OUTCOMES, f"Unsupported completion outcome {fields[OUTCOME]!r}")
            require((CAUSE_ID in fields) == (CAUSE_PRODUCER in fields), "Incomplete primary fault reference")
            require(CAUSE_ID not in fields or fields[OUTCOME] in FAILURES,
                    "Only failed or timed-out executions can cite a primary fault")
            if DURATION in fields:
                fields[DURATION] = float(fields[DURATION])
        object.__setattr__(self, "attributes", MappingProxyType(fields))

    @property
    def ref(self) -> EventRef:
        return EventRef(self.attributes[PRODUCER], self.attributes[EVENT_ID])


@dataclass(frozen=True)
class Observation:
    """Shared inputs for constructing an event, including explicit occurrence time."""

    execution: Execution
    ref: EventRef
    timestamp_ns: int
    observed_ns: Optional[int] = None
    trace: Optional[TraceContext] = None

    def _event(self, name: str, fields: Attributes, extra: Optional[Attributes]) -> Event:
        base = {
            "robot.fleet.id": self.execution.fleet_id,
            "robot.id": self.execution.robot_id,
            EXECUTION: self.execution.execution_id,
            PRODUCER: self.ref.producer_id,
            EVENT_ID: self.ref.event_id,
            **fields,
        }
        extras = dict(extra or {})
        overlap = extras.keys() & (base.keys() | _EVENT_FIELDS)
        require(not overlap, f"Use typed inputs for reserved attributes: {sorted(overlap)}")
        return Event(name, self.timestamp_ns, self.observed_ns, {**base, **extras}, self.trace)

    def mission_started(self, *, attributes: Optional[Attributes] = None) -> Event:
        return self._event(STARTED, {}, attributes)

    def mission_completed(self, outcome: Outcome, *, duration_s: Optional[float] = None,
                          primary_fault: Optional[EventRef] = None,
                          attributes: Optional[Attributes] = None) -> Event:
        fields: dict[str, Scalar] = {OUTCOME: Outcome(outcome).value}
        if duration_s is not None:
            fields[DURATION] = duration_s
        if primary_fault is not None:
            fields[CAUSE_ID] = primary_fault.event_id
            fields[CAUSE_PRODUCER] = primary_fault.producer_id
        return self._event(COMPLETED, fields, attributes)

    def mission_observed(self, reason: str, *, attributes: Optional[Attributes] = None) -> Event:
        return self._event(OBSERVED, {EVIDENCE: reason}, attributes)

    def fault_raised(self, component: str, code: str, *, catalog: Optional[str] = None,
                     attributes: Optional[Attributes] = None) -> Event:
        fields = {COMPONENT: component, FAULT_CODE: code}
        if catalog is not None:
            fields[CATALOG] = catalog
        return self._event(RAISED, fields, attributes)

    def fault_observed(self, code: str, reason: str, *, component: Optional[str] = None,
                       catalog: Optional[str] = None,
                       attributes: Optional[Attributes] = None) -> Event:
        fields = {FAULT_CODE: code, EVIDENCE: reason}
        if component is not None:
            fields[COMPONENT] = component
        if catalog is not None:
            fields[CATALOG] = catalog
        return self._event(FAULT_OBSERVED, fields, attributes)
