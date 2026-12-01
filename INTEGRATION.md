# RoboOTel integration guide

## Event contract

The packaged [registry](robootel/registry.json) lists required and optional fields, types, and lifecycle names. Inspect it with `robootel registry`. These are experimental project conventions, with OpenTelemetry carrying them as named log records.

| Event | When to emit it | Additional data |
| --- | --- | --- |
| `robot.mission.started` | An authority reports active execution. | Stable execution and producer identity. |
| `robot.mission.completed` | An authority records the terminal outcome. | Outcome, optional elapsed seconds from a trustworthy elapsed clock, optional primary fault reference. |
| `robot.mission.observed` | A source reports supporting progress or incomplete evidence. | Reason, such as a snapshot or cached status with no source terminal timestamp. |
| `robot.fault.raised` | A source confirms that a specific fault occurred for the execution. | Component name, native code, optional catalog. |
| `robot.fault.observed` | A source sees fault evidence in a snapshot or report. | Code, observation reason, optional component and catalog. |

Required identity on every event is fleet, robot, execution, producer, and event ID. Each event ID belongs to its producer and fleet. Allocate the ID before export and keep it stable across retries. In a multi-tenant system, enforce isolation with authenticated routing and query each tenant independently.

The query groups events by fleet, robot and execution. It counts one logical terminal outcome per execution and raises a data-quality error for competing terminal records or contradictory copies of the same event. An explicitly cited primary fault may be pending until its matching raised event arrives in the same execution. Fault snapshots remain supporting evidence. Known-outcome failure rate counts failed and timed out outcomes over succeeded, failed, timed out and canceled outcomes. Completed unknown and executions with no completion remain visible outside that denominator.

Use Unix nanoseconds for occurrence and optional observation time. Observation time can be later than occurrence and comes from the collector or observer. A typed event about a snapshot represents the observation itself. When source time is unavailable, retain the snapshot and identify the gap. Derive elapsed duration from a compatible elapsed clock. Keep model-specific attributes in a source or vendor namespace. The Python API supports string, boolean, signed 64-bit integer, and finite floating-point attributes.

## Map an existing stack

### Capture envelope and clocks

A capture has `capture_version: 1`, a `source` of `ros2` or `vda5050`, a fleet ID in `fleet`, and a `records` array. Each record has a stable ID, a robot identity, a source-specific kind and payload, and the execution or goal identity expected by that adapter. Supply absolute Unix nanoseconds as decimal strings in `source_ns` and `observed_ns`, or use integer `source_ms` and `observed_ms` offsets with an explicit `base_time_ns` in the envelope. Use one representation per timestamp. For older offset-only envelopes, pass the original anchor with `robootel normalize --base-ns`.

For VDA 5050, record the exact `protocol_version`, currently `2.1.0` or `3.0.0` for the fixture mapping. A versioned `mqtt.state` record includes matching `payload.version`. When supplied, its MQTT `topic` must identify a state stream with a matching protocol major. The adapter validates routing and the fields it consumes. Full native schema and live controller conformance are separate checks.

Use `robootel report --timeline` to include an ordered view of producer, event identity, occurrence and observation times, available reason and duration, and trace IDs. The order uses occurrence time with a stable tie-breaker. Observation time can expose late delivery. It does not establish source clock synchronization or causality.

### ROS 2 and Nav2

Choose the authority that owns the complete unit of work. If a Nav2 action is only a step, keep its goal UUID as supporting evidence and use the fleet execution ID for mission joins. Record the active and terminal times at the authority. Preserve ROS result status independently from the optional Nav2 error code. A cancel request or acknowledgement is supporting evidence until the authority confirms the final result.

The capture-envelope examples use `goal.executing`, `goal.result`, `goal.cancel_requested`, and `diagnostic`. Supply observer time for a diagnostic or cached status and source time for known transitions. The library treats a cached terminal result without a source terminal time as an observation. See the [ROS fixture](examples/source/ros2.json) and [ROS 2 adapter analysis](ADAPTERS.md#ros-2-and-nav2).

Use the [native capture guide](NATIVE_CAPTURE.md) to run the Jazzy integration test and embed the authoritative action hook.

### VDA 5050

Supply a stable execution ID from the fleet controller, separate from order updates. Use an authorized controller hook to emit start and terminal facts. Treat passive MQTT `state` records and their errors as snapshots. For example, a child action marked `FAILED` does not establish the controller's terminal outcome. Supply a producer-qualified fault reference only if the authority identified it.

The capture-envelope examples use `controller.started`, `controller.resolved`, `controller.fault`, and `mqtt.state`. The first three are integration hook records, while the last wraps selected native fields. See the [VDA fixture](examples/source/vda5050.json) and [source mapping](ADAPTERS.md#vda-5050-fleets-without-ros).

The [native capture guide](NATIVE_CAPTURE.md#capture-vda-5050-state-over-mqtt) covers the MQTT subscriber, its exact-topic and order inventory, and the distinct controller authority path.

### Build an adapter for another source

Begin with a supported native record and identify its subject, stable reference, clock, and authority. Construct a RoboOTel event through `Observation` and export it through the existing pipeline. Return an observed event when the evidence establishes only a snapshot. Add fixtures for delayed delivery, a reboot or clock reset where relevant, and one feature the source cannot report. Document the supported source version, field provenance, permissions, and known gaps before publishing support claims.

## Use an existing OpenTelemetry SDK

If your process already configures an OpenTelemetry Python LoggerProvider, reuse its logger and processor. Recent SDKs expose the named-log API shown below. Your application controls SDK dependencies, shutdown, sampling context, exporter configuration, and credentials. [OpenTelemetry Python Logs API](https://opentelemetry-python.readthedocs.io/en/stable/api/_logs.html)

```python
from robootel import __version__
from robootel.integrations import emit_to_logger

logger = logger_provider.get_logger("robootel", version=__version__)
emit_to_logger(event, logger)
```

Use an explicit `TraceContext` when copying a known ROS or fleet span. When absent, the logger can use its current context. Incident joins use execution identity even if a trace is missing or sampled out.

## Transport and operations

- `encode_logs` creates an OTLP ExportLogsServiceRequest without network access. `decode_logs` reads named events from an OTLP JSON batch and skips unrelated records.
- `HttpExporter` sends a caller-owned batch to a complete OTLP logs URL. Use HTTPS and pass any credentials from your deployment configuration. The exporter reports full or partial acknowledgement at that hop. It raises `ExportError` on transport failures, unexpected responses, or HTTP errors, and exposes the HTTP status and retry classification.
- An OTLP partial-success response is terminal for the batch. Handle its rejected count and warning without resending the same request. A transport retry can duplicate delivery. Keep IDs and timestamps stable. [OTLP specification](https://opentelemetry.io/docs/specs/otlp/)
- Use the application's standard SDK and Collector for durable queues, batching, backpressure and retry where applicable. This library's synchronous HTTP helper provides a simple path for gateways and evaluation. Run buffering and I/O outside robot control loops. The [production notes](OPERATIONS.md) provide failure cases and measurement criteria.
- Allowlist source fields. Keep raw images, LiDAR, operator text and similar payloads in appropriately governed storage. Use an explicitly permitted reference when linking a recording to an incident.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Report shows `observed_only` | Confirm the integration has access to the mission authority and matching execution identity. |
| Primary fault remains pending | Check the confirmed raised event has the cited producer and event ID, the same robot and execution, and was delivered within retention. |
| Conflicting event IDs | Ensure IDs are unique per fleet and producer, stable across retries, and used for only one immutable fact. |
| Collector returns 404 or a protocol error | Check that the connection targets its full OTLP/HTTP logs path, usually `/v1/logs`, and that the HTTP receiver is enabled. |
| Export says success but no data appears | Verify the Collector pipeline, downstream acceptance, backend query window, and source timestamps. Collector acknowledgement covers one hop. |
