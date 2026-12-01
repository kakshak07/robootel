"""Capture actual ROS 2 action transitions at the owning server."""

from time import time_ns
from uuid import UUID

from .adapters import CAPTURE_VERSION
from .model import nonempty, require


class ActionCapture:
    """Build capture records from rclpy ServerGoalHandle and ROS action results.

    Call started in the execute callback and resolved immediately after the
    server sets its terminal state. The caller supplies its own record sink.
    ROS is supplied by the runtime rather than installed as a pip dependency.
    """

    def __init__(self, *, fleet: str, robot: str, producer: str, action_name: str) -> None:
        self.fleet = nonempty(fleet, "fleet")
        self.robot = nonempty(robot, "robot")
        self.producer = nonempty(producer, "producer")
        self.action_name = nonempty(action_name, "action name")

    def _record(self, kind, goal_handle, payload, *, execution_id=None, timestamp_ns=None):
        goal = str(UUID(bytes=bytes(goal_handle.goal_id.uuid)))
        record = {
            "kind": kind, "id": f"{goal}:{kind}", "robot": self.robot,
            "producer": self.producer, "goal_uuid": goal, "action_name": self.action_name,
            "source_ns": str(time_ns() if timestamp_ns is None else timestamp_ns),
            "payload": payload,
        }
        if execution_id is not None:
            record["execution_id"] = nonempty(execution_id, "execution ID")
        return record

    def started(self, goal_handle, *, execution_id=None, timestamp_ns=None) -> dict:
        """Record the active transition for a goal the application owns."""
        require(goal_handle.status == 2, "Expected an executing ROS 2 goal")
        return self._record("goal.executing", goal_handle, {}, execution_id=execution_id,
                            timestamp_ns=timestamp_ns)

    def resolved(self, goal_handle, result, *, execution_id=None, timestamp_ns=None) -> dict:
        """Record the authoritative terminal state after succeed, abort, or canceled."""
        require(goal_handle.status in {4, 5, 6}, "Expected a terminal ROS 2 goal")
        native = {}
        if hasattr(result, "error_code"):
            native["error_code"] = int(result.error_code)
        return self._record("goal.result", goal_handle,
                            {"status": goal_handle.status, "result": native},
                            execution_id=execution_id, timestamp_ns=timestamp_ns)

    def envelope(self, records) -> dict:
        return {"capture_version": CAPTURE_VERSION, "source": "ros2", "fleet": self.fleet,
                "records": list(records)}
