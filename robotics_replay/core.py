"""Compatibility surface for the original replay example."""

from dataclasses import replace

from robootel.adapters import normalize_capture as normalize
from robootel.model import COMPLETED, EXECUTION, EVENT_ID, STARTED, Event, require
from robootel.otlp import encode_logs
from robootel.query import incident_report


REPLAY_ID = "robot.replay.id"


def replay_events(events, replay_id):
    return (replace(event, attributes={**event.attributes, REPLAY_ID: replay_id}) for event in events)


def otlp_logs(events, replay_id):
    return encode_logs(replay_events(events, replay_id), service_name="robotics-replay")
