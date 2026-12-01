from dataclasses import replace
from pathlib import Path
import unittest

from robotics_replay.__main__ import load_stages
from robotics_replay.core import (
    COMPLETED, EVENT_ID, EXECUTION, STARTED, incident_report, normalize, otlp_logs,
)


FIXTURES = Path(__file__).resolve().parents[1] / "examples" / "source"
BASE_NS = 1_800_000_000_000_000_000


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.initial, self.delayed = load_stages(sorted(FIXTURES.glob("*.json")), BASE_NS)

    def test_delayed_fault_is_linked_without_changing_totals(self):
        before = incident_report(self.initial)
        after = incident_report(self.delayed + list(reversed(self.initial)) + self.delayed)
        self.assertEqual(before["counts"], {
            "failed": 1, "observed_only": 1, "open": 1, "succeeded": 1, "timed_out": 1,
        })
        self.assertEqual(after["counts"], before["counts"])
        self.assertEqual(after["failure_rate_known"], 2 / 3)
        first = next(m for m in before["missions"] if m["status"] == "timed_out")
        last = next(m for m in after["missions"] if m["status"] == "timed_out")
        self.assertEqual(first["primary_fault"]["status"], "pending")
        self.assertEqual(last["primary_fault"]["status"], "confirmed")
        self.assertEqual(last["primary_fault"]["code"], "drive_timeout")

    def test_authority_and_snapshot_boundaries(self):
        missions = {m["status"]: m for m in incident_report(self.initial)["missions"]}
        self.assertTrue(missions["succeeded"]["execution"].endswith("02"))
        self.assertIn("cancel_requested", missions["succeeded"]["evidence_notes"])
        self.assertTrue(missions["open"]["execution"].endswith("03"))
        self.assertIn("terminal_time_unavailable", missions["open"]["evidence_notes"])
        self.assertEqual(missions["observed_only"]["execution"], "order-432/run-1")
        self.assertEqual(missions["observed_only"]["supporting_faults"][0]["code"], "tool_offline")
        self.assertIsNone(missions["failed"]["primary_fault"])
        self.assertEqual(missions["failed"]["supporting_faults"][0]["evidence"], "observed")

    def test_references_stay_with_the_execution(self):
        fault = self.delayed[0]
        different_execution = replace(fault, attributes={
            **fault.attributes, EXECUTION: "order-432/run-1",
        })
        report = incident_report(self.initial + [different_execution])
        timeout = next(m for m in report["missions"] if m["status"] == "timed_out")
        self.assertEqual(timeout["primary_fault"]["status"], "pending")

    def test_conflicting_duplicate_and_terminal_are_rejected(self):
        close = next(record for record in self.initial if record.name == COMPLETED)
        with self.assertRaisesRegex(ValueError, "Conflicting copies"):
            incident_report(self.initial + [replace(close, timestamp=close.timestamp + 1)])
        second_close = replace(close, attributes={**close.attributes, EVENT_ID: "other-close"})
        with self.assertRaisesRegex(ValueError, "Multiple terminal results"):
            incident_report(self.initial + [second_close])

    def test_ros_exact_terminal_and_invalid_clock(self):
        record = {"kind": "goal.result", "id": "close", "robot": "amr",
                  "goal_uuid": "goal", "source_ms": 0, "payload": {"status": 5}}
        capture = {"source": "ros2", "fleet": "fleet", "records": [record]}
        self.assertEqual(incident_report(normalize(capture, BASE_NS))["counts"], {"canceled": 1})
        record["source_ms"] = True
        with self.assertRaisesRegex(ValueError, "millisecond offset"):
            normalize(capture, BASE_NS)

    def test_otlp_shape_uses_native_event_and_decimal_clock(self):
        event = self.initial[0]
        request = otlp_logs([event], "replay")
        record = request["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]
        self.assertEqual(record["eventName"], STARTED)
        self.assertEqual(record["timeUnixNano"], str(BASE_NS + 1_000_000_000))
        self.assertEqual(record["observedTimeUnixNano"], record["timeUnixNano"])


if __name__ == "__main__":
    unittest.main()
