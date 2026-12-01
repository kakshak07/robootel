import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
import unittest

from robootel import (
    EventRef, Execution, ExportError, HttpExporter, Observation, Outcome, TraceContext,
    decode_logs, encode_logs, incident_report, load_registry,
)
from robootel.integrations import emit_to_logger


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.execution = Execution("warehouse", "robot-2", "execution-1")
        self.start = Observation(self.execution, EventRef("controller", "start-1"), 100)

    def test_registry_outcomes_and_immutable_event(self):
        self.assertEqual(set(load_registry()["outcomes"]), {outcome.value for outcome in Outcome})
        attributes = {"vendor.number": 42}
        event = self.start.mission_started(attributes=attributes)
        attributes["vendor.number"] = 2
        self.assertEqual(event.attributes["vendor.number"], 42)
        with self.assertRaises(TypeError):
            event.attributes["vendor.number"] = 9
        with self.assertRaisesRegex(ValueError, "reserved attributes"):
            self.start.mission_started(attributes={"robot.id": "overwrite"})

    def test_scalar_and_trace_round_trip(self):
        trace = TraceContext("AB" * 16, "CD" * 8, 1)
        resolved = Observation(self.execution, EventRef("controller", "end-1"), 200, 220, trace)
        event = resolved.mission_completed(
            Outcome.TIMED_OUT, duration_s=0.5, primary_fault=EventRef("drive", "fault-1"),
            attributes={"example.count": 2**60, "example.flag": True, "example.unicode": "Δ"},
        )
        payload = encode_logs([event], service_name="fleet-test")
        self.assertEqual(decode_logs(json.loads(json.dumps(payload))), [event])
        self.assertEqual(event.trace.trace_id, "ab" * 16)
        with self.assertRaises(ValueError):
            TraceContext("00" * 16, "CD" * 8)
        with self.assertRaises(ValueError):
            resolved.mission_completed(Outcome.SUCCEEDED, primary_fault=EventRef("drive", "fault-1"))
        for invalid in (float("nan"), -1, True):
            with self.assertRaises(ValueError):
                resolved.mission_completed(Outcome.SUCCEEDED, duration_s=invalid)

    def test_report_resolves_only_confirmed_cause(self):
        completed = Observation(self.execution, EventRef("control", "end"), 200).mission_completed(
            Outcome.FAILED, primary_fault=EventRef("drive", "fault-1"))
        evidence = Observation(self.execution, EventRef("drive", "fault-1"), 150)
        start = self.start.mission_started()
        observed = evidence.fault_observed("drive_offline", "state_snapshot")
        confirmed = evidence.fault_raised("drive", "drive_offline")
        self.assertEqual(incident_report([start, completed, observed])["missions"][0]
                         ["primary_fault"]["status"], "pending")
        self.assertEqual(incident_report([confirmed, start, completed])["missions"][0]
                         ["primary_fault"]["status"], "confirmed")

    def test_report_detects_conflicting_attribute_types(self):
        different_types = [self.start.mission_started(attributes={"vendor.flag": value})
                           for value in (True, 1, 1.0)]
        with self.assertRaisesRegex(ValueError, "Conflicting copies"):
            incident_report(different_types)

    def test_logger_receives_standard_fields(self):
        delivered = []

        class Logger:
            def emit(self, **kwargs):
                delivered.append(kwargs)

        event = self.start.mission_started()
        emit_to_logger(event, Logger())
        self.assertEqual(delivered[0]["event_name"], "robot.mission.started")
        self.assertEqual(delivered[0]["timestamp"], 100)
        self.assertEqual(delivered[0]["attributes"]["robot.event.id"], "start-1")

    def test_http_partial_success_and_retryable_response(self):
        requests = []

        class Collector(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_POST(self):
                requests.append((self.headers["Content-Type"], json.loads(
                    self.rfile.read(int(self.headers["Content-Length"])))))
                status = 200 if len(requests) == 1 else 503
                self.send_response(status)
                self.end_headers()
                if status == 200:
                    self.wfile.write(b'{"partialSuccess":{"rejectedLogRecords":"1","errorMessage":"test"}}')

        with HTTPServer(("127.0.0.1", 0), Collector) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                exporter = HttpExporter(f"http://127.0.0.1:{server.server_port}/v1/logs")
                event = self.start.mission_started()
                self.assertEqual(exporter.export([event], service_name="test").rejected_records, 1)
                with self.assertRaises(ExportError) as raised:
                    exporter.export([event], service_name="test")
                self.assertTrue(raised.exception.retryable)
                self.assertEqual(raised.exception.status, 503)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0][0], "application/json")
        self.assertEqual(decode_logs(requests[0][1]), [event])


if __name__ == "__main__":
    unittest.main()
