from dataclasses import replace
import unittest

from robootel import EventRef, Outcome, incident_report, normalize_capture
from robootel.vda5050 import VdaCapture


class VdaCaptureTests(unittest.TestCase):
    def setUp(self):
        self.binding = VdaCapture(fleet="fleet", robot="unit", protocol_version="3.0.0")
        self.snapshot = {"version": "3.0.0", "headerId": 12, "timestamp": "2026-01-01T00:00:00.123456789Z",
                         "orderId": "order", "manufacturer": "vendor", "serialNumber": "serial",
                         "errors": [{"errorType": "blocked", "errorDescription": "ignore this"}]}
        self.at = 1_800_000_000_000_000_000

    def state(self, **changes):
        options = {"topic": "vda5050/v3/vendor/serial/state", "payload": self.snapshot,
                   "producer": "gateway", "execution_id": "run-1", "received_ns": self.at}
        return self.binding.state(**{**options, **changes})

    def test_repeated_publication_preserves_time_and_event_identity(self):
        records = [self.state(), self.state(received_ns=self.at + 10)]
        events = normalize_capture(self.binding.envelope(records))
        self.assertEqual(events[0].timestamp % 1_000_000_000, 123456789)
        self.assertEqual(events[2], replace(events[0], observed=self.at + 10))
        self.assertEqual(events[0].ref.producer_id, "gateway")
        self.assertNotIn("errorDescription", records[0]["payload"]["errors"][0])
        report = incident_report(events)
        self.assertEqual(report["counts"], {"observed_only": 1})

    def test_rejects_header_and_topic_identity_disagreements(self):
        with self.assertRaisesRegex(ValueError, "disagrees"):
            self.state(topic="vda5050/v3/vendor/another/state")
        with self.assertRaisesRegex(ValueError, "headerId"):
            self.state(payload={**self.snapshot, "headerId": -1})
        with self.assertRaisesRegex(ValueError, "timestamp"):
            self.state(payload={**self.snapshot, "timestamp": "2026-01-01"})

    def test_authority_delivers_explicit_fault_correlation(self):
        fault = EventRef("drive", "fault-1")
        completion = self.binding.resolved("run-1", EventRef("controller", "closed"), self.at,
                                           Outcome.TIMED_OUT, primary_fault=fault)
        evidence = self.binding.fault("run-1", fault, self.at - 1, component="drive", code="blocked")
        result = incident_report(normalize_capture(self.binding.envelope([completion, evidence])))
        self.assertEqual(result["missions"][0]["primary_fault"]["status"], "confirmed")


if __name__ == "__main__":
    unittest.main()
