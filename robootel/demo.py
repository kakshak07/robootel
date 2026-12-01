"""A small synthetic incident available in an installed wheel."""

from .model import EventRef, Execution, Observation, Outcome
from .query import incident_report


def demo_report() -> dict:
    execution = Execution("demo", "amr-01", "order-431/run-1")
    fault_id = EventRef("drive-monitor", "drive-fault")
    base = 1_800_000_000_000_000_000
    started = Observation(execution, EventRef("fleet-controller", "start"), base).mission_started()
    closed = Observation(execution, EventRef("fleet-controller", "closed"),
                         base + 7_000_000_000).mission_completed(
                             Outcome.TIMED_OUT, duration_s=7, primary_fault=fault_id)
    fault = Observation(execution, fault_id, base + 6_800_000_000,
                        base + 8_000_000_000).fault_raised("drive", "drive_timeout")
    return {
        "before_delayed_delivery": incident_report([started, closed], include_timeline=True),
        "after_delayed_delivery": incident_report([started, closed, fault], include_timeline=True),
    }
