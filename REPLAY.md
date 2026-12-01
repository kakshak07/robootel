# Cross-stack incident replay

The experimental Python replay maps ROS 2 action and diagnostics examples and VDA 5050 fleet-hook and MQTT state examples to OTLP logs. A shared query shows terminal outcomes, pending and confirmed fault references, supporting fault observations, and gaps in terminal evidence. The [source fixtures](examples/source) are synthetic, partial envelopes shaped around the relevant source fields. They are intended for replay and mapping tests. A real integration will need capture hooks, inventory mapping, and verified outcome authority.

## Run locally

Use Python 3.9 or newer from the project directory. The local replay uses only the standard library.

```sh
python3 -m robotics_replay
python3 -m unittest discover -s tests -v
python3 verify_examples.py
```

The report has two stages. It first shows one success, one failure, one timeout, one open execution with insufficient terminal timing evidence, and one execution observed only through a state snapshot. The timeout starts with a pending primary fault. The delayed record resolves the reference to `drive/drive_timeout` and leaves mission counts unchanged. A ROS cancel request followed by a successful result counts as success. The standalone verifier checks the earlier v0.1 OTLP examples.

For a smaller packaged example, run `robootel demo` after installation. To inspect the versioned capture replay as a single report, follow the [example commands](examples/README.md).

## Run through a Collector and backend

Use [OpenTelemetry Collector Core v0.166.0](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0) and [VictoriaLogs v1.38.0](https://github.com/VictoriaMetrics/VictoriaLogs/releases/tag/v1.38.0) or compatible releases. The validated setup used their macOS ARM64 release binaries. In one terminal, start VictoriaLogs. In another, start the Collector using the project config.

```sh
victoria-logs-prod -httpListenAddr=127.0.0.1:9428 -storageDataPath=/tmp/robotics-replay-data
```

```sh
otelcol --config examples/collector.yaml
```

Run the replay in a third terminal.

```sh
python3 -m robotics_replay --collector http://127.0.0.1:4318 --backend http://127.0.0.1:9428
```

The client sends OTLP JSON to the Collector. The Collector forwards logs to VictoriaLogs over OTLP. The client retrieves results through the VictoriaLogs query API, isolating records with a new replay ID on every run. It checks that the same incident query produces the same report for both local and backend records before and after delayed delivery. The demo config uses local loopback.

When no capture paths are supplied, backend replay moves the built-in synthetic offsets to a recent anchor so they fall in the backend's ingestion window. For explicit capture paths, replay preserves recorded timestamps and uses `--base-ns` only to supply a known missing anchor. Those records are exported to the configured endpoint and must fit its retention and timestamp policies.

## Evidence boundaries

- A ROS goal represents the whole execution only when the fixture or capture authority says it does. A result retrieved from cache without a source terminal timestamp becomes evidence with observation provenance. The incident report shows the missing timing reason.
- The VDA MQTT adapter treats state messages and active errors as observations. The controller hook supplies authoritative mission resolutions and identifies the confirmed cause. Controller hook records are project envelopes around internal decisions.
- Deduplication is scoped to one replay and keyed by fleet, producer, and event ID. Source occurrence and stable attributes must match on retries. Query joins also require the same robot and execution. Production tenant isolation and durable deduplication need separate validation.
