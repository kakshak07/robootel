# Common robotics telemetry library

**Preimplementation design · November 30, 2026**

Build a vendor-neutral library that lets independent robot integrations produce telemetry with the same meaning. Use the [research inventory](RESEARCH.md) to choose inputs and the [v0.1 mission draft](SPEC.md) as a working example. The first production-shaped slice should answer four questions across ROS 2 and a non-ROS fleet controller: which executions ran, how they ended, which evidence explains a failure, and which records are missing or unreliable.

## What to build

| Component | Owns | Public contract |
| --- | --- | --- |
| Semantic registry | Signal names, types, units, enum meanings, identity rules, and stability | Versioned machine-readable definitions and examples. Validate and generate bindings with Weaver where its model fits. |
| Common library | Typed input values, validation, deterministic normalization, and conversion to OTel instruments | A small API for recording robot observations. Pure normalization should run without any robot stack, broker, network, or Collector. |
| Source adapters | How an OEM or middleware represents identities, states, source times, and native error codes | A documented version-specific mapping and capability manifest. Adapters may retain the state needed to interpret snapshots. |
| OTel integration | Resource and scope setup, OTel context, batching and export integration | Use the platform's OTel SDK. Use the Collector for forwarding, retry, and durable queues where supported. Applications may provide their existing OTel providers. |
| Conformance fixtures and queries | Source input, expected normalized output, and operator-visible results | Maintain both source-to-OTel golden fixtures and backend-neutral expected query results. Validate independent implementations by behavior. |

Use one semantic contract with multiple bindings. Start with Python for normalization, replay, and gateway prototyping. Implement native C++ instrumentation once source captures expose the real interface requirements. Use the same fixtures for both. Keep Go, Rust, and embedded bindings demand-driven. Using the same schema and tests provides interoperability across languages without introducing a shared native binary dependency. [OpenTelemetry language SDKs](https://opentelemetry.io/docs/languages/) · [Weaver](https://github.com/open-telemetry/weaver)

## What to cater to

| Area | First implementation | Expansion after validation |
| --- | --- | --- |
| Work execution | Mission start when observed, terminal result, explicit primary fault reference, trace correlation if available, and execution duration if reliable | Dispatch/queue latency, phase and subtask spans, handoffs, concurrent assignments, and recovery actions |
| Faults and health | Component identity, source catalog/version if available, native code, fault occurrence, and evidence quality | Clears and acknowledgements, severity mappings, safety-state observations, fault rates, and common classes justified by multiple catalogs |
| Connectivity and fleet | Producer/session identity, delayed delivery, loss indicators, and distinct last-contact versus controller health semantics | Coverage and freshness SLIs, time offline, fleet utilization, and disconnected operation profiles |
| Controllers and actuators | A design probe for timing, telemetry access, and sample loss | Period and jitter distributions, missed deadlines, load, temperature, joint state, servo and drive faults |
| Navigation and manipulation | Capture the final mission outcome and associated fault through one ROS 2 action path | Planning latency, recovery, localization quality, frame-aware transforms, grasp or tooling outcomes |
| Sensing and perception | Recording reference model and privacy rules | Sensor freshness, effective rate, source-versus-transport drops, processing latency, calibration/model provenance |
| Power and compute | Reuse existing OTel process/system vocabulary for gateway telemetry | Battery charge versus health, voltage and current conventions, power/thermal state, and resource usage tied to software versions |
| Simulation and replay | Test clock-domain and replay isolation using recorded fixtures | Simulator integration, deterministic playback, scenario and seed identity, and side-by-side physical/simulated runs |
| Integration surfaces | ROS 2/Nav2 and non-ROS VDA 5050 controller. Test one industrial or embedded source as a design probe. | OPC UA Robotics, RTDE and other OEM APIs, Open-RMF, MassRobotics, MAVLink, micro-ROS, and additional integrations based on demand and evidence |

The public boundary is observation. An adapter can record an emergency stop, a safety-controller fault, or manual takeover with source provenance. The telemetry pipeline has no role in commanding the robot or deciding whether operation can continue. Use read-only access where the controller exposes it. [OPC UA Robotics use cases](https://reference.opcfoundation.org/specs/OPC-40010-1/5) · [UR RTDE guide](https://docs.universal-robots.com/tutorials/communication-protocol-tutorials/rtde-guide.html)

## Identity, time, and evidence

### Identity and scope

These are logical model fields. Their spelling and placement in OTLP remain provisional.

| Value | Scope and lifetime | Example design rule |
| --- | --- | --- |
| Tenant namespace | Established by authenticated ingestion or deployment configuration | Authorization and joins use this value. An event's self-declared attributes cannot grant access to another tenant. |
| Fleet and robot | Fleet namespace and stable robot-local identifier | A gateway listening to multiple robots puts subject identity on each record. Set common immutable emitter details on the OTel Resource. |
| Producer namespace | Stable identity assigned to the originating adapter or authority | Multiple gateway replicas representing the same source share a namespace if they can also coordinate stable native event identity. |
| Session or boot | Changes on restart or replay session, scoped to its producer/device | Use it to interpret counters, device-relative clocks, and sequence numbers. Preserve the original boot for buffered records. |
| Mission execution | Unique within the fleet, assigned robot, and execution authority | Internal retries retain the execution ID. An independently started run or reassignment receives a new ID. Keep the fleet order ID separately for grouping. |
| Event identity | Stable logical record within tenant and producer namespace | Allocate the ID before handing off to a retrying transport. A cross-source fault reference includes both producer namespace and event ID. |
| Provenance | Source protocol/version, mapping version, and emitter scope | Resource attributes can carry stable emitter information. Record-level fields carry details that vary per observation. Capture approved opaque native references where needed for investigation. |

Normalize robot aliases through operator-supplied configuration, with bounded scope and auditable revisions. Default to opaque string IDs produced by the source or allocated by the authority. Avoid deriving persistent identity from topic names, IP addresses, or display labels. For v0.1 fixtures, an import mapping can preserve their fleet/robot-scoped IDs in a legacy namespace. It must preserve the existing fault joins. [OTel Resource SDK](https://opentelemetry.io/docs/specs/otel/resource/sdk/)

### Clock model

Each observation carries the clock domain of the source time and whatever conversion evidence is available. An epoch estimate is useful when anchored by a documented conversion. Preserve boot ID, conversion method, and uncertainty where known. Distinguish these values:

- **Occurrence.** When the source reports the event happened. Populate OTel Timestamp with a usable Unix-epoch occurrence time. Keep boot-relative or simulated source values as source data.
- **Observation.** When OTel instrumentation first observes the record on its collection clock. Preserve this across buffering in the same pipeline. A separate observer can record its own observation as collection metadata.
- **Ingestion.** When a backend received the record. This is a backend fact and can be hours after occurrence.
- **Elapsed duration.** Calculate from paired endpoints on a compatible elapsed clock. Specify how pauses count. If a clock resets or a cross-device duration lacks adequate synchronization, mark duration unavailable.

Evaluate three cases separately. An authoritative controller recording its own resolution can use the time it makes that decision. A gateway that sees an old fault with no source timestamp can preserve useful evidence in a diagnostic log and omit the OTel occurrence timestamp. A simulated timeline gets an explicit simulation/run identity and can enter a test pipeline with simulated time preserved separately from wall-clock time. Keep missing-time diagnostics visible, and label any observed-time queries explicitly. Source occurrence time is required for the typed OTel events in the current v0.1 profile. [OTel Logs Data Model](https://opentelemetry.io/docs/specs/otel/logs/data-model/) · [OTel event conventions](https://opentelemetry.io/docs/specs/semconv/general/events/) · [ROS clock design](https://design.ros2.org/articles/clock_and_time.html)

### Data quality and capabilities

Use distinguishable outcomes for unsupported (the interface never exposes it), unknown (the producer has insufficient evidence), stale (last known with age), invalid (source value fails validation), and redacted (collection policy removed it). Represent numeric zero as a valid measurement. Keep the reason at the least granular level that remains useful. For example, advertise unsupported source timestamps as an adapter capability and emit an event-level flag when an ordinarily available timestamp is malformed.

For every adapter document supported signal kinds, known version ranges, how identity is assigned, clock domains, available quality indicators, source update model, fields with lossy normalization, and how to reproduce a capture. Some adapters can observe snapshots and some can report transitions. Freshness thresholds and sampling policy belong in deployment configuration. A disconnected collector or a missing heartbeat provides limited evidence about robot health. [MAVLink heartbeat](https://mavlink.io/en/services/heartbeat.html) · [ROS QoS source documentation](https://github.com/ros2/ros2_documentation/blob/rolling/source/ROS-Framework/interfaces/topics/About-Quality-of-Service-Settings.rst)

For the later spatial profile, require a frame identifier with a stated scope, time, and coordinate convention. A pose relative to a warehouse map includes the map identity or revision needed to interpret it. A conversion advertises the transform source and timing quality. Preserve uncertainty where available and use closed-form, tested conversions for supported units. A missing transform produces an unavailable normalized value while retaining the source reading under its native frame. [ROS units and coordinate conventions](https://github.com/ros-infrastructure/rep/blob/master/rep-0103.rst) · [Mobile platform frames](https://github.com/ros-infrastructure/rep/blob/master/rep-0105.rst)

## Mission and fault behavior

### Lifecycle and authority

| Source observation | Common interpretation |
| --- | --- |
| Command submitted or accepted but still waiting | Queue or acceptance observation. It contributes zero active executions until the authoritative start. |
| Assigned robot enters active execution | Authority emits the start when exposed by the integration. Measure duration only when both endpoints are trustworthy. |
| Paused, replanned, recovered, or retried within the same execution | Optional transition or suboperation. Keep the execution ID. |
| Cancel requested or a single child action fails | Supporting evidence. The execution remains open until its authority records a terminal outcome. |
| Authority closes after confirmed success, failure, cancellation, or deadline expiration | One logical completion with explicit outcome. A deadline expiring somewhere along the request path requires evidence that it caused the authoritative termination. |
| Authority deliberately closes with insufficient evidence | Terminal `unknown`. A missing completion remains an unresolved execution and contributes a distinct coverage indicator. |
| Authority revises a terminal outcome | Capture the discrepancy during the pilot. Stabilize an explicit correction model only after seeing representative cases. The consumer surfaces conflicting completions rather than choosing by arrival order. |

Assign one authoritative producer per execution in the pilot. In ROS 2, the top-level action server is suitable when one accepted goal represents the whole mission. For VDA 5050, use the configured controller's order resolution and persist the execution identity across order updates. A passive feed with insufficient lifecycle evidence publishes only the supported observations. [ROS 2 actions](https://design.ros2.org/articles/actions.html) · [VDA 5050](https://github.com/VDA5050/VDA5050/blob/main/VDA5050_EN.md)

### Fault occurrences and correlation

Capture native fault catalog and code, stable component identity, and an occurrence ID. Keep a repeated snapshot on the same occurrence until a clear or other reliable boundary. A new occurrence may have the same code. Some sources expose no clear or sequence. In those integrations, surface the limitations of the snapshot rather than manufacturing a recurrence count. Preserve vendor-specific severity and raw lifecycle state where safe. Add a normalized severity only when the mapping is documented and testable.

Support four distinct relationships. A **subject relationship** joins events on execution identity. A **confirmed cause** is an explicit event reference from the authority and must resolve within that execution for the pilot. Other related faults are evidence. Native **trace context** links software operations when available. An **artifact reference** lets an operator inspect a recording around the incident. Timestamp proximity is useful for investigation, with uncertainty visible. It cannot establish an authoritative cause.

When a cause arrives late, keep the unresolved reference and resolve it on a later query. Reject a reference into another tenant, fleet, robot, or execution. Use native W3C context where the carrier supports it. For asynchronous work with multiple possible parents, use appropriate span links and keep execution identity independent of trace sampling. Never reuse a mission ID as a trace ID. [W3C Trace Context](https://www.w3.org/TR/trace-context/) · [OTel tracing API](https://opentelemetry.io/docs/specs/otel/trace/api/)

For example, a configured fleet authority records a timeout and cites a drive fault whose event identity it learned through the control-side status channel. The corresponding telemetry record remains buffered on the robot. The dashboard first shows one timeout with an unresolved fault link. When the gateway uploads the fault, the same query resolves the link using the producer-qualified event ID. A second upload of the fault retains its identity and leaves the counts unchanged. If the authority never receives an explicit fault identity, the dashboard can still list associated faults without assigning one as the cause.

## API and OTLP projection

The following is a conceptual Python surface. Names and constructors are internal until adapter and conformance tests settle invariants.

```python
recorder = TelemetryRecorder(
    identity=producer_identity,
    sink=otel_sink,
)

recorder.record(MissionStarted(execution=execution, stamp=started, event_id=start_id))
recorder.record(FaultRaised(
    subject=execution.subject, execution=execution, stamp=fault_time,
    event_id=fault_id, catalog=native_catalog, code=native_code,
    component=component,
))
recorder.record(MissionCompleted(
    execution=execution, stamp=resolved, event_id=completion_id,
    outcome=Outcome.TIMED_OUT, elapsed_seconds=elapsed,
    primary_fault=EventReference(fault_producer, fault_id),
))
```

Use typed constructors for supported observations. Validate identifiers, enums, units, finite numbers, timestamp provenance, and cross-field requirements before export. An invalid observation returns a structured error or diagnostic counter according to the adapter contract. Acceptance into a process queue reports local admission only. Test injection points should include the sink and clock; a pure function should project a typed event to its normalized representation without creating threads. Sources that only need to submit fault events can declare that capability and omit execution context for non-mission faults once that profile exists.

| Signal | Use | Rule |
| --- | --- | --- |
| OTel log event | Durable semantic evidence for lifecycle and faults | Use EventName and typed attributes. Keep optional native trace/span fields. Avoid embedding a full robot message in the body by default. |
| OTel span | Timed software operation, such as dispatch, planning, or an RPC | Use existing messaging or RPC conventions where relevant. Span status records the operation's result; the authoritative mission outcome lives on the completion event. |
| OTel metric | Fleet or component aggregates for alerting | Define type, unit, population, measurement source, and dimensions. Use an allowlist of bounded dimensions. Execution IDs, serial numbers, arbitrary errors, and raw topic names stay off default metric dimensions. |
| Native artifact | High-rate or high-volume evidence | Record approved references with format/schema, time range and clock domain, channels, checksum if available, and access policy. Keep raw capture and credentials out of operational events. |

Start with event-derived metrics in the consumer so deduplication happens before counting. Revisit on-device instruments after deciding who owns the aggregation and how retransmissions, process resets, and histogram temporality affect it. The demo's defined rate is failed plus timed out divided by known terminal outcomes, including canceled. Publish that population explicitly and report cancellations, unknown closures, and observably open executions separately. Use a named event-time window and publish coverage/late-arrival rules so dashboards can explain revised totals. [OTel metric conventions](https://opentelemetry.io/docs/specs/semconv/general/metrics/) · [Metrics SDK](https://opentelemetry.io/docs/specs/otel/metrics/sdk/)

## Runtime and operational requirements

| Requirement | First design | Verification |
| --- | --- | --- |
| Read-only integration | Observe through SDK hooks, native subscriptions, or gateway connectors with minimum permissions. Separate telemetry process credentials from control credentials. | A denied connector, unavailable Collector, or disabled telemetry leaves the robot's normal control path operating as expected. |
| Bounded overhead | Keep allocation-heavy work, serialization, and I/O outside deadline-sensitive loops. Use existing real-time-safe handoff mechanisms if a source hook requires them. Set explicit rate, queue, and payload limits. | Compare telemetry enabled and disabled under equivalent load. Report loop p99/p99.9 jitter and misses, CPU, RSS, disk, bandwidth, and drop counts on the tested hardware. Agree budgets before claiming support. [ROS real-time tools](https://control.ros.org/lyrical/doc/realtime_tools/doc/index.html) |
| Delivery and backpressure | Use the SDK and Collector's supported queue and retry behavior. Prefer disk-backed Collector queues where deployment permits. Bound retention and define what is dropped first. Preserve IDs past process handoff if that boundary is advertised as durable. | Exercise hours offline, short spikes, full disks, process kill/restart, slow consumers, and OTLP partial-success responses. Record loss and retry outcomes. Avoid layering independent retry loops without a measured need. [Collector resiliency](https://opentelemetry.io/docs/collector/resiliency/) · [OTLP](https://opentelemetry.io/docs/specs/otlp/) |
| Duplicate and out-of-order input | Deduplicate logical event IDs within an explicit retention window or persistent indexed store. Separate immutable source facts from collection metadata. Repeated IDs with different immutable payloads become visible conflicts. | Replay exact copies and late faults in multiple orders. Verify no double counts within the declared window. Identify the failure mode beyond that window. |
| Security and privacy | Authenticate the source and destination, scope access at ingestion, redact before export, and keep recordings in access-controlled storage. Limit payloads and attributes. Reject untrusted artifact locations unless explicitly configured. | Try cross-tenant collisions, credentials in URLs and payloads, asset IDs that reveal sensitive data, and malformed or oversized records. [OTel sensitive data guidance](https://opentelemetry.io/docs/security/handling-sensitive-data/) |
| Self-observability | Expose accepted, invalid, redacted, dropped, retried, and rejected counts, buffer use, exporter latency, and adapter freshness. Emit bounded diagnostics locally when remote export fails. | A pilot operator can distinguish robot silence, adapter failure, queue overflow, and Collector rejection when the system has evidence for each. |

## Conformance and rollout

### Required scenarios

| Scenario | Expected observable behavior |
| --- | --- |
| Both stacks execute a success and a confirmed failure | One completion per execution; the same aggregate population and fault-lookup logic works for both. |
| Cancel request races with result; a subtask retries | Exactly the outcome recorded by the authority. A retried action leaves the mission execution identity intact. |
| Gateway sees only snapshots; robot drops off the network | Snapshot quality and last contact remain visible. Absence of a terminal event stays unresolved. |
| Fault buffers offline; completion arrives first | Query lists an unresolved reference, then resolves it on later ingest. Unrelated faults remain supporting evidence. |
| Process/device restarts; clock jumps; simulation replays | Preserve real execution identity and event IDs for buffered records. Separate new boot/replay identities. Only compute valid durations. |
| Replay and retry duplicate events; conflicting payload appears | Exact duplicates count once. A conflicting duplicate becomes a data-quality error with bounded diagnostic output. |
| Two tenants use same local IDs; native fault IDs are reused by two producers | Authenticated scoping isolates tenants and producer-qualified references resolve uniquely. |
| Optional context or future enum arrives | Accept the supported portion per version policy. Mark unknown enum dispositions explicitly. Missing trace context leaves mission correlation usable. |
| Queue saturates on representative hardware | The system exposes the loss policy and does not create an unbounded backlog. Control-path overhead stays within agreed budgets. |

Use three verification levels for each claimed integration. **Mapping tests** compare native inputs with expected normalized evidence. **Pipeline tests** pass output through a stock Collector and query a backend, comparing results with the local evaluator. **Deployment tests** confirm source permissions, runtime overhead, clock behavior, and restart recovery on representative hardware. Record which events were observed directly, inferred, or unavailable. Make evidence and test limitations part of the release notes.

### Build order

1. **Collect and pin representative inputs.** Capture or obtain authorized examples for ROS 2 action results and diagnostics, VDA 5050 controller outcomes and errors, and one industrial or embedded source. Capture success, timeout, cancel, reconnect, clock/reset, and duplicate scenarios. Record versions and deployment context. Simulated captures are useful for development. Integration claims need representative live evidence.
2. **Implement the smallest executable slice.** Create an experimental registry, typed Python normalization for mission starts/completions and associated faults, an OTLP event projection, and the two mapping adapters. Reuse the existing verifier as a regression baseline. Keep source capture, normalization, export, and query expectations independently testable.
3. **Exercise production-shaped delivery.** Feed a stock Collector, a log backend, and a replay harness. Test delayed uploads, cross-tenant/source ID conflicts, missing timestamps, and overload. Establish CPU, memory, and time budgets with operators, then benchmark the pilot hardware.
4. **Test portability before stabilizing.** Reimplement one integration path in native C++ with the same fixtures. Use the industrial or embedded probe to challenge identity, clock, and capability assumptions. Add one real integration at a time and publish precise supported-version and capability matrices.
5. **Propose the conventions upstream.** Compare overlapping fields with TraceHouse and OpenTelemetry maintainers. Review machine-readable definitions, stability policy, licensing, and governance with independent implementers. Use additive schema changes where possible, retain legacy fixtures, and document migrations for breaking changes. [TraceHouse vocabulary](https://tracehouse.robotops.com/docs/reference/glossary/) · [Writing OTel conventions](https://opentelemetry.io/docs/specs/semconv/how-to-write-conventions/) · [OTel schemas](https://opentelemetry.io/docs/specs/otel/schemas/)

### Decisions that require pilot evidence

| Decision | Evidence needed |
| --- | --- |
| Stable namespaces and field names | Cross-check existing conventions and show matching meanings across two independent producers. |
| Exactly how identities survive failover, reassignment, and firmware reset | Observe independent controllers and gateway replicas in restart/failover scenarios. Check whether the source can supply durable IDs. |
| Corrections after terminal resolution | Gather documented controller behavior for late acknowledgements and amended outcomes. Replay realistic examples through an event-time query. |
| Durability, capacity, and retention defaults | Measure event rates, outage lengths, available storage, and rate of late evidence. Choose explicit defaults for the tested device class. |
| Broader platform support and first domain expansion | Measure deployed runtimes and incident demand. Confirm any extension in at least two meaningful integrations before treating it as portable. |

The current evidence consists of documented source behavior and synthetic OTLP mission fixtures. The build can start with the experimental normalization and replay path. Stable field names, platform claims, and performance guarantees depend on the live validation above.
