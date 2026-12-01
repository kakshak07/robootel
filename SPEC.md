# Robotics Telemetry Semantic Conventions

**Draft v0.1 · Mobile robot mission execution**

This profile lets operators compare mission outcomes across fleets and find the fault associated with a failed execution. Producers emit structured OpenTelemetry log events over OTLP. Existing fleet interfaces and robot middleware supply the source data. Names in this draft are provisional.

## Identity and execution boundaries

| Attribute | Type | Placement | Definition |
| --- | --- | --- | --- |
| `robot.fleet.id` | string | Event | Stable fleet identifier, unique within the telemetry environment. |
| `robot.id` | string | Event | Stable identifier for the assigned physical robot, unique within its fleet. |
| `robot.mission.execution.id` | string | Event | Identifier assigned to one accepted execution on that robot. |
| `robot.event.id` | string | Event | Stable ID for this logical event, unique within `(robot.fleet.id, robot.id)`. |
| `service.name` | string | Resource | Service that emitted the telemetry, such as the fleet controller or robot diagnostics service. |

The execution begins when the designated mission authority records the transition into active execution. Queued time precedes this boundary. Internal retries keep the execution ID. A new execution after terminal resolution or reassignment uses a new ID. Producers MUST preserve both execution and event IDs when retransmitting. Consumers MUST deduplicate on `(robot.fleet.id, robot.id, robot.event.id)` and surface differences in event name, occurrence time, event attributes, or trace context as data quality errors. Observation time can differ across copies.

## Mission completion

The designated mission authority MUST emit one logical `robot.mission.completed` event for each started execution that it resolves. The event's OTel `Timestamp` records that resolution. A source that only reports a subtask result may emit completion when that subtask constitutes the entire mission or when the mission authority separately resolves the whole mission.

| Attribute | Type | Requirement | Definition |
| --- | --- | --- | --- |
| `robot.mission.outcome` | string | Required | One of the outcomes below. |
| `robot.mission.duration` | double | Conditional | Elapsed seconds from active execution to resolution, including pauses and internal retries. Emit when both boundaries can be measured reliably on the same elapsed-time clock. Zero is permitted. |
| `robot.mission.cause_event.id` | string | Optional | `robot.event.id` of the fault explicitly identified by the mission authority as the primary cause of `failed` or `timed_out`. |

| Outcome | Meaning |
| --- | --- |
| `succeeded` | The authority confirmed the mission met its completion criteria. |
| `failed` | The authority ended execution due to an error or unmet completion criteria. |
| `canceled` | The authority confirmed cancellation as the terminal outcome. A cancellation request alone leaves the outcome unresolved. |
| `timed_out` | The authority ended execution because its execution deadline expired. |
| `unknown` | The authority closed the execution without enough evidence to classify its result. A missing completion event leaves the execution unresolved. |

Count one completion per execution. For the example failure-rate query, divide `failed` plus `timed_out` by the number of known outcomes, including confirmed cancellations in the denominator. Report `unknown` separately. The rate is undefined when the denominator is zero.

## Mission fault and correlation

Emit `robot.fault.raised` for a fault associated with a specific mission execution. Its OTel `Timestamp` records when the fault was raised. The same active fault retains its event ID when repeated in status snapshots. A recurrence after recovery has a new ID. Faults outside an execution are outside this profile.

| Attribute | Type | Requirement | Definition |
| --- | --- | --- | --- |
| `robot.component.name` | string | Required | Stable component name within the robot. |
| `robot.fault.code` | string | Required | Stable code from the emitting component's fault catalog. Consumers compare codes within the source catalog's scope. |

Join mission faults and completions on fleet, robot, and execution ID. Resolve `robot.mission.cause_event.id` only against a fault with the same identity. Other faults on the execution are related evidence. A target that has yet to arrive leaves the cause reference unresolved until matching telemetry is available.

When trace context is available, producers SHOULD attach the native OTel trace and span IDs to their events. Propagate context through supported carriers so the fleet dispatch and robot execution spans can be linked. Preserve the execution identity across middleware boundaries that lack trace propagation. A shared trace identifies related work and may contain multiple executions. [W3C Trace Context](https://www.w3.org/TR/trace-context/) · [OTel Logs Data Model](https://opentelemetry.io/docs/specs/otel/logs/data-model/)

## Clocks and delayed delivery

Use the event occurrence time on the source clock for OTel `Timestamp` and retain it when replaying a buffered event. If occurrence time is unavailable, preserve that uncertainty in a diagnostic outside this profile. OTel instrumentation populates `ObservedTimestamp` when it observes the record. A collector can observe an event long after it occurred, and independent clocks can disagree. Derive elapsed mission duration from an elapsed-time clock and resolve causal references by ID, even if records arrive out of order. [OTel event conventions](https://opentelemetry.io/docs/specs/semconv/general/events/) · [OTel Logs Data Model](https://opentelemetry.io/docs/specs/otel/logs/data-model/)

## Source mappings

| Source | Execution mapping | Outcome and fault mapping |
| --- | --- | --- |
| ROS 2 action | Use the goal UUID when one accepted goal represents the whole mission. Use the mission authority's execution ID when an execution spans several goals. | Map authoritative `SUCCEEDED`, `ABORTED`, and `CANCELED` outcomes to `succeeded`, `failed`, and `canceled`. A recorded deadline termination can refine `ABORTED` to `timed_out`. A ROS diagnostic supplies fault evidence when the adapter can link it to the execution. |
| VDA 5050 fleet controller | Persist a controller execution ID for the assigned order execution. Order updates retain that ID. | Use the fleet controller's authoritative order resolution. `actionStates` and `errors` supply supporting evidence. An individual action's `FAILED` state can also occur during cancellation, so the controller's recorded disposition determines the mission outcome. |

References for these mappings are the [ROS 2 action design](https://design.ros2.org/articles/actions.html), [ROS diagnostics](https://index.ros.org/p/diagnostic_msgs/), and [VDA 5050 specification](https://github.com/VDA5050/VDA5050/blob/main/VDA5050_EN.md).

TraceHouse already documents `robot.id` and `robot.component.name` in its OTel span vocabulary. Their use here on event records is provisional. Review naming and placement with the maintainers before proposing conventions upstream. [TraceHouse glossary](https://tracehouse.robotops.com/docs/reference/glossary/)

## Interoperability example

Run `python3 verify_examples.py` from this directory. The two synthetic OTLP/JSON log batches model a ROS 2 adapter and a non-ROS fleet controller. A shared query reports six completed executions, two failures including timeouts, one unknown outcome, and a 40% failure rate among the five known outcomes. It resolves both primary faults, including a late fault without trace context, and counts a retransmitted event only once.

The fixtures exercise the event contract and the shared query. A pilot can use the same checks with telemetry from two live integrations and confirm that the execution boundaries and fault mappings hold in deployment.
