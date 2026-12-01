# Robotics telemetry source adapters

**Engineering research and acceptance matrix · November 30, 2026**

Implement an adapter around each source's actual evidence. Begin with an instrumented ROS 2/Nav2 action path and an independent VDA 5050 fleet-controller hook. Capture a separate passive VDA MQTT stream to verify its more limited capabilities. Use OPC UA and RTDE for industrial design probes, MAVLink/PX4 and micro-ROS for boot-clock and constrained-device probes, and MCAP to exercise playback and artifact correlation. These mappings are implementation proposals backed by source documentation. The listed native captures and hardware runs are acceptance work.

## Evidence contract for every adapter

| Concern | Required design behavior | Capability declaration |
| --- | --- | --- |
| Native protocol and build | Record protocol/schema version, producer software version where available, adapter version, and mapping revision. Treat a new major version as a separate mapping until tested. | Source product and firmware or distribution, schema/dialect, and field-level support status. |
| Subject and producer | Resolve tenant/site/fleet and canonical robot through inventory. Preserve native source aliases in permitted event data. Scope identifiers by the producer and partition relevant session state by boot or connection. | Inventory resolution source, uniqueness scope, and available restart evidence. |
| Native input type | Distinguish authoritative transitions, polled snapshots, received messages, inferred changes, replayed content, and opaque artifacts. | Available transition hooks, polling cadence, counter semantics, and loss visibility. |
| Occurrence and observation | Keep source timestamp and clock domain, gateway receive time, and conversion confidence distinct. Only emit canonical occurrence when its source can justify the value. | Epoch, boot-relative, simulated, uncertain, or unavailable. Declare timestamp coverage per signal. |
| Outcome authority | Choose the one producer responsible for closing a particular execution. Passive adapters report progress and faults with evidence and may attach execution identity when a verified mapping exists. | Terminal outcome, active start, and causal fault references as separate capabilities. |
| Snapshot reconciliation | Preserve stable occurrence identities where the source provides reliable keys. Disappearance across a gap leaves continuity uncertain. Bound the cache, persist its epoch if claiming restart continuity, and expose evictions. | Whether the adapter supports snapshot change detection, explicit clear events, crash recovery, or only point-in-time evidence. |
| Fault taxonomy | Preserve native catalog and code before adding any common class or severity. Carry a code scope when only locally meaningful. Filter descriptions and vendor-specific parameters before export. | Native severity, mapped severity, confirmation quality, and cause-link source. |
| Loss boundary | Track each loss indicator at its actual layer. A source may skip samples while transport is operating correctly. Missing or invalid indicators remain unknown. | Known skips, possible gaps, consumer-side overflow, or unavailable. |
| Access and payload safety | Keep ingestion or SDK hooks read-only wherever the source permits. Use field allowlists and size limits. Approval for reading source telemetry does not authorize collecting arbitrary native bytes or operator text. | Transport permissions, read scope, and redaction policy. |

Implement capability flags per **source version and integration mode**. For example, an authoritative VDA fleet hook can support mission completion while a passive MQTT reader of the same fleet supports only observations. Capability declarations must stay true during startup and degraded operation. Report dynamic loss or stale evidence alongside them.

## ROS 2 and Nav2

**First build.** Instrument the owner of a Jazzy `NavigateToPose` goal and correlate robotics diagnostics through a separately configured source. Pin the deployed ROS distribution, Nav2 release, RMW implementation, and QoS profile with every capture. Exercise a second RMW with the same golden inputs. Use the action goal UUID as the native execution reference only when the goal represents one entire mission. If an external mission scheduler owns the mission, use its execution ID and attach Nav2 goal identity as subordinate evidence. [ROS 2 action design](https://design.ros2.org/articles/actions.html) · [Jazzy NavigateToPose definition](https://api.nav2.org/actions/jazzy/navigatetopose.html)

| Source signal | Map | Boundary and test |
| --- | --- | --- |
| Goal acceptance and execution hook | Record optional acceptance and a separate active start | `ACCEPTED` can precede `EXECUTING`. When instrumentation observes only acceptance, active duration stays unavailable. Rejected goals are admission outcomes outside the current mission denominator. |
| GetResult service or action server terminal hook | `SUCCEEDED` to succeeded, `ABORTED` to failed, `CANCELED` to canceled | A result contains terminal status and a user-defined payload. Origin-side instrumentation captures the completion time at the transition. A client observing a cached final result knows when it received it, which may be much later. |
| Nav2 result `error_code` and `error_msg` | Native code in the pinned Nav2 action catalog; optionally filtered description | Keep ROS terminal status and Nav2 error code separate. A deadline maps to timed out only when the issuer or action authority records it as the reason for terminal resolution. Preserve domain error as evidence when status and payload disagree. |
| CancelGoal and goal status | Cancellation request, accepted cancellation, and terminal cancellation as distinct states | A successful cancel service response can precede actual terminal resolution. Replay a cancel racing with success and use the retained authoritative outcome. |
| Nav2 feedback | Sampled pose, navigation time, estimated remaining time, and recovery count when supported | Feedback is progress evidence. It may miss terminal boundaries, arrive late, or aggregate recovery within one mission. Preserve pose frame and time; avoid treating navigation duration as an externally owned mission duration. |
| `diagnostic_msgs/DiagnosticArray` | Native component status and diagnostic observation | Preserve `level`, `name`, `hardware_id`, and approved keys. `STALE` is freshness-related evidence. Repeated status arrays do not identify distinct fault activations. Component hardware IDs require inventory mapping. |
| Middleware and trace hook | Native trace context if available, execution identity independently | Support explicit context propagation when the message contract permits it. Trace sampling, RMW changes, or disabled instrumentation must leave mission/fault joins intact. |

Prefer a wrapper or explicit hook at the top-level server or authority. Passive action status and rosbag captures are useful inputs, with documented limits. Capture result caching, status QoS, server restart, and more than one namespace on a shared robot. Validate offered and requested QoS so subscription incompatibility is visible. Keep `PoseStamped` and source header timestamps in their original domain until the adapter can resolve ROS simulated time versus Unix time. [ROS diagnostic message](https://github.com/ros2/common_interfaces/blob/jazzy/diagnostic_msgs/msg/DiagnosticStatus.msg) · [ROS 2 QoS](https://github.com/ros2/ros2_documentation/blob/rolling/source/ROS-Framework/interfaces/topics/About-Quality-of-Service-Settings.rst) · [ROS clock design](https://design.ros2.org/articles/clock_and_time.html)

## VDA 5050 fleets without ROS

**First build.** Use two independently deployable sources. The controller hook supplies dispatch, activation, authoritative terminal outcome, and execution identity across updates. The MQTT reader supplies independently collected robot state and provenance. As a reference mapping, pin 3.0.0. Retain a separate 2.1.0 compatibility fixture before making a version support claim. Review the pinned schemas rather than copying topic shapes between releases. [VDA 5050 3.0.0 recommendation](https://github.com/VDA5050/VDA5050/blob/3.0.0/VDA5050_EN.md) · [VDA 5050 2.1.0 recommendation](https://github.com/VDA5050/VDA5050/blob/2.1.0/VDA5050_EN.md)

| Source signal | Map | Boundary and test |
| --- | --- | --- |
| Topic namespace and payload `manufacturer`, `serialNumber`, `version` | Native robot alias and schema routing | Resolve against deployment inventory. Check conflicts between configured endpoint, topic and payload. Avoid globally identifying a robot by serial alone. |
| `orderId`, `orderUpdateId`, node/edge sequence IDs | Order reference and progress; controller-issued canonical execution ID | An order update extends or revises work. It does not create a fresh mission. Backwards, repeated and missing updates are fixture cases. A later execution or reassignment needs fresh canonical identity. |
| `state` with `driving`, `paused`, `operatingMode`, `lastNodeId`, `nodeStates`, `edgeStates` | Current component or order progress | Empty lists, idle status, and the last visited node provide state evidence. Map completion only through explicit controller resolution with supported semantics. |
| `actionStates` and `instantActionStates` | Child-action observation and cancel workflow evidence | A child `FAILED` can occur during cancellation or a local failure. A child `FINISHED` closes the action. Verify the controller's separate terminal order outcome. |
| `errors[]` with `errorType`, `errorLevel`, `errorReferences` | Native active-error snapshot and possible order/action evidence | Keep the native code and stable reference fields. When inferring active fault occurrences, compare complete successive snapshots with continuity checks. Disappearance after a disconnect may mean missed history. Authority supplies a confirmed causal reference. |
| `powerSupply` and `safetyState` | Power and safety state snapshots when supported | Version-gate power fields. Preserve safety state terminology and observation provenance. Repeated snapshots support current-state diagnostics. |
| `connection` including retained broker last will | MQTT-level connectivity evidence | Broker last will may carry an old payload timestamp and header ID. Use observation time as observer evidence, never as exact robot failure time. |
| Per-topic `headerId` and header `timestamp` | Transport continuity and source message time | Header ID increments per topic. Even a valid gap has multiple explanations. The source message time may describe publication of a snapshot rather than the occurrence of each fault in it. |

Passive collection acceptance should include a retained ONLINE or will message at first subscribe, repeated active error arrays, a dead broker, a reconnect after a long gap, and data from multiple robots on the same broker. Save broker metadata such as receipt time and retained flag with the raw fixture where permitted. Confirm the independent controller gives the same mission IDs to its outcome event and the correlation lookup.

## Industrial probes

### OPC UA Robotics condition monitoring

Browse and record the actual server model as well as the advertised companion version. Pin the OPC Robotics and Devices models, vendor firmware, and server certificate/endpoint in the test manifest. Resolve namespace URI and NodeId against the live namespace array. Treat namespace-index and display-name changes as configuration or model changes. Probe `MotionDeviceSystemType`, controller and motion-device identities, `SafetyStateType`, and a `MotorType` `ParameterSet`. An industrial cell can contain multiple devices and controllers; start with a configured subject map. [OPC UA Robotics](https://reference.opcfoundation.org/specs/OPC-40010-1/full)

- **Readings.** Capture the complete DataValue, including StatusCode, source timestamp, and server timestamp when available. Preserve uncertainty and substitute no value for a Bad DataValue. Use declared `EngineeringUnits` for analog values. `MotorTemperature` may be null on hardware with no sensor. `EffectiveLoadRate` is a vendor-computed percent with a potentially different integration window. Avoid pooling it across vendors before confirming the measurement windows. [OPC UA DataValue](https://reference.opcfoundation.org/specs/OPC-10000-4/7.11) · [OPC Robotics MotorType](https://reference.opcfoundation.org/specs/OPC-40010-1/full)
- **Subscriptions and reconnect.** Record requested and revised sampling/publishing intervals and configured queue size. Retain overflow/sequence indications when exposed. Reconcile reconnect and duplicate delivery as subscription events. A stream gap cannot confirm a stopped robot. [UA monitored-item queue behavior](https://reference.opcfoundation.org/specs/OPC-10000-4/5.13.1.5)
- **Alarms.** Where Alarms & Conditions is supported, preserve native ConditionId, BranchId, EventId, severity, and state as available. Test retained-state refresh separately from new activation, active-to-inactive transitions, acknowledgment, and branches. A refreshed active alarm can predate the subscription. Identify a confirmed production job outcome only through a separate job authority. [Alarms and Conditions model](https://reference.opcfoundation.org/specs/OPC-10000-9/5) · [ConditionRefresh](https://reference.opcfoundation.org/specs/OPC-10000-9/5.5.7)

### Universal Robots RTDE

Negotiate and record protocol revision and controller version; configure an output recipe and check the negotiated field types. Negotiate only needed outputs. Choose a conservative sampling rate to start and benchmark on representative hardware. A paired test must verify that any expected field exists for the actual model and firmware. [UR RTDE guide](https://docs.universal-robots.com/tutorials/communication-protocol-tutorials/rtde-guide.html)

| RTDE output | Interpretation |
| --- | --- |
| `timestamp` | Seconds since controller start. Detect decrease/reset as a clock-domain boundary with separate restart evidence where available. Use receive clock for observation. |
| `actual_q`, `actual_qd`, `target_q`, `joint_temperatures` | Joint measurements/targets. Preserve joint order and distinguish targets from measured values. Confirm units from the pinned recipe or driver before normalization. |
| `actual_TCP_pose` | Position with the UR pose representation. Validate frame and rotation-vector convention before exposing a common pose or comparing with ROS quaternion poses. |
| `robot_mode`, `runtime_state`, `safety_status` or `safety_status_bits` | Controller, program and safety observations. These are distinct state machines. Program stopping can have multiple causes and cannot establish fleet job failure by itself. |
| Gaps in `timestamp` or sampled values | The controller can skip output packets under load. Classify as discontinuity until the cause is observable. Reject exact missing counts from time deltas alone. |

Test the same robot across restart or version change, an unsupported output, a delayed read, intentional sampling, a controller-side skip and a stopped program while the observer remains connected.

## MAVLink, PX4, and constrained devices

| Input | Adapt | Guardrail |
| --- | --- | --- |
| MAVLink system/component identity and `HEARTBEAT` | Source endpoint + system ID + component ID; role, health-state observation and last contact | IDs are scoped within the MAVLink network. Multi-link duplicates and components sharing a system ID require separate handling. Missing heartbeat is link or evidence status. [MAVLink heartbeat](https://mavlink.io/en/services/heartbeat.html) · [Routing](https://mavlink.io/en/guide/routing.html) |
| MAVLink frame sequence | Native sequence when the observed link is suitable | The 8-bit sequence wraps. Filtering, routing, and merged channels can make loss calculations invalid. Declare whether the capture point sees a single complete channel before inferring loss. [MAVLink packet loss](https://mavlink.io/en/guide/packet_loss.html) |
| `SYSTEM_TIME`, `TIMESYNC`, message-specific stamps | Boot-relative and epoch observations, conversion anchors and uncertainty | Keep timestamp semantics by message and field. Test 32-bit boot-millisecond wrap separately from restart. Correlation across components requires clock evidence. [MAVLink common messages](https://mavlink.io/en/messages/common) · [TIMESYNC](https://mavlink.io/en/services/timesync.html) |
| `SYS_STATUS`, `BATTERY_STATUS`, `STATUSTEXT` | Versioned health flags, battery instance/value, bounded diagnostic text observation | Honor invalid-value sentinels, units, battery instance and text chunking if supported. A literal zero can be meaningful. Keep severity native and avoid treating arbitrary text as a stable fault catalog. [MAVLink common messages](https://mavlink.io/en/messages/common) · [Battery protocol](https://mavlink.io/en/services/battery.html) |
| MAVLink mission item/progress or command ACK | Execution evidence through configured authority only | Item progress and request acceptance may exist without an authoritative mission completion. Design a probe using explicit controller resolution for outcomes. [MAVLink mission protocol](https://mavlink.io/en/services/mission.html) · [Command protocol](https://mavlink.io/en/services/command.html) |
| PX4 ULog | Keep native file, format/version, topic/subscription identity, log timebase, and dropout information | A dropout record denotes lost logging messages, with its own duration field. Event counts cannot be reconstructed from duration alone. Preserve per-subscription monotonicity and use log artifacts through approved references. [PX4 ULog format](https://docs.px4.io/main/en/dev_log/ulog_file_format) |
| micro-ROS over Micro XRCE-DDS | Collect at the agent or a gateway, retain origin/session provenance, and distinguish device ticks from optional synchronized epoch | Probe agent restart, firmware restart, unsynced and synced clock, lossy network, and queue pressure. Keep bounded firmware messages and avoid putting export or durable I/O on sensitive device loops. [micro-ROS API guide](https://github.com/micro-ROS/micro-ros.github.io/blob/master/_docs/tutorials/programming_rcl_rclc/micro-ROS/micro-ROS.md) · [micro-ROS RMW](https://github.com/micro-ROS/rmw_microxrcedds) |

Pin actual firmware and dialects before enabling normalization. Prefer already available messages and authorized offline logs for early tests. A read-only collector should observe existing streams without emitting control commands.

## MCAP and replay

Use the recorder's dataset/session ID, file or artifact ID, channel ID scoped to the file, schema and message encoding, and covered time range to reference relevant evidence. Store an approved recording location and checksum when available. Bind robot and clock-domain metadata to the recording or channel where known. Allow position, point-cloud, camera, and controller traces to retain their native encoding. [MCAP format](https://mcap.dev/spec) · [rosbag2](https://github.com/ros2/rosbag2)

- MCAP `log_time` is recording time. `publish_time` can be set to `log_time` when publication time is unavailable. Read source message headers for distinct occurrence time only when the schema and clock provenance support it. Equality between both MCAP fields cannot identify whether a fallback occurred.
- MCAP `sequence` may reflect the middleware, a recorder-assigned sequence, or zero for unused. Inspect channel metadata and the recording policy before asserting missing publisher messages. Renumbered or rewritten recordings can invalidate a file-offset or sequence-derived event identity.
- Use an explicit replay run identity and a separate replay query scope. Re-exporting archived operational events for recovery should preserve their immutable original IDs and time context. Treat a simulated re-execution as a new run. Pause, seek, repeated ranges, split files, and time jumps each need fixture coverage.
- For index-based links, cap scan sizes and validate any third-party file against format constraints before decompression or decoding. Unknown channels or an unavailable external artifact should leave the operational incident query usable.

## Source captures and release acceptance

Store cleared-for-reuse native fixtures separately from generated OTLP. Include capture manifest, raw selected records, expected normalized records with intentional omissions, and query assertions. Synthetic captures can validate the mapping algorithm. Live source/version claims require a real source or explicitly labeled supported emulator run.

| Slice | Minimum fixture grid | Release evidence |
| --- | --- | --- |
| ROS 2/Nav2 A01–A05 | Accept then execute and succeed; rejected/queued goal; cancellation racing with success; client obtains cached result late; abort with unrelated diagnostic and one explicit fault link | Two action outcomes from real or explicitly simulated Nav2 and verified handling of changed QoS/RMW. Replaying captured traffic yields the same deduplicated query output. |
| VDA 5050 A06–A10 | Order extension plus stale update; action failure inside canceled mission; controller timeout with delayed fault; retained will with old header; two robots with locally repeated IDs | Controller and passive MQTT capabilities checked independently. Controller version registered, raw supported payloads schema-validated, and restart/reconnect outcome retained. |
| Industrial A11–A14 | UA null temperature and Bad DataValue; ConditionRefresh followed by real transition; RTDE timestamp reset; skipped outputs plus program stopped | Report actual available fields, native timing/quality, throughput, and capability. Infer no authoritative fleet mission outcomes from these fixtures. |
| MAVLink and embedded A15–A19 | Heartbeat silence with known observer alive; mixed link sequences and wrap; boot-relative clock reset and TIMESYNC drift; ULog dropout; MCU and agent restart under bounded queue | Distinguish observed state, transport gaps, recording loss, and invalid measurements. Publish timestamp conversion confidence and loss limits. |
| Replay A20–A23 | Missing publish time; unknown schema; repeated/pause/seek replay; corrupted or inaccessible artifact | Originals retain stable identity for recovered data. Replayed and operational queries remain isolated and missing recordings leave fault links usable. |

Only the first two adapters need canonical mission events for the initial cross-vendor demonstration. An industrial or embedded probe must still show that normalized identity, timing provenance, and quality semantics work on at least one independent source with no mission authority. Promote individual capabilities with recorded source evidence, rather than relying on support for a protocol name alone.
