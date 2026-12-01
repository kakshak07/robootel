#pragma once

#include <cmath>
#include <cstdint>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include <nlohmann/json.hpp>

namespace robootel {

struct Execution {
  std::string fleet_id;
  std::string robot_id;
  std::string execution_id;
};

struct EventRef {
  std::string producer_id;
  std::string event_id;
};

struct Observation {
  Execution execution;
  EventRef ref;
  std::uint64_t timestamp_ns;
  std::optional<std::uint64_t> observed_ns = std::nullopt;
};

enum class Outcome { succeeded, failed, canceled, timed_out, unknown };

namespace detail {

inline const std::string& nonempty(const std::string& value, const char* field) {
  if (value.find_first_not_of(" \t\r\n\f\v") == std::string::npos) {
    throw std::invalid_argument(std::string("Missing or invalid ") + field);
  }
  return value;
}

inline std::string_view outcome_name(Outcome outcome) {
  switch (outcome) {
    case Outcome::succeeded: return "succeeded";
    case Outcome::failed: return "failed";
    case Outcome::canceled: return "canceled";
    case Outcome::timed_out: return "timed_out";
    case Outcome::unknown: return "unknown";
  }
  throw std::invalid_argument("Invalid outcome");
}

inline nlohmann::json attribute(const std::string& key, const char* kind, nlohmann::json value) {
  return {{"key", key}, {"value", {{kind, std::move(value)}}}};
}

}  // namespace detail

class Event {
 public:
  static Event mission_started(const Observation& source) {
    return Event("robot.mission.started", source);
  }

  static Event mission_completed(const Observation& source, Outcome outcome,
                                 std::optional<double> duration_s = std::nullopt,
                                 const std::optional<EventRef>& cause = std::nullopt) {
    Event event("robot.mission.completed", source);
    event.append("robot.mission.outcome", "stringValue", detail::outcome_name(outcome));
    if (duration_s) {
      if (!std::isfinite(*duration_s) || *duration_s < 0) {
        throw std::invalid_argument("Invalid mission duration");
      }
      event.append("robot.mission.duration", "doubleValue", *duration_s);
    }
    if (cause) {
      if (outcome != Outcome::failed && outcome != Outcome::timed_out) {
        throw std::invalid_argument("Primary fault requires a failure or timeout");
      }
      event.append("robot.mission.cause_producer.id", "stringValue",
                   detail::nonempty(cause->producer_id, "cause producer"));
      event.append("robot.mission.cause_event.id", "stringValue",
                   detail::nonempty(cause->event_id, "cause event"));
    }
    return event;
  }

  static Event fault_raised(const Observation& source, const std::string& component,
                            const std::string& code, const std::optional<std::string>& catalog = std::nullopt) {
    Event event("robot.fault.raised", source);
    event.append("robot.component.name", "stringValue", detail::nonempty(component, "component"));
    event.append("robot.fault.code", "stringValue", detail::nonempty(code, "fault code"));
    if (catalog) {
      event.append("robot.fault.catalog", "stringValue", detail::nonempty(*catalog, "fault catalog"));
    }
    return event;
  }

  const nlohmann::json& log_record() const noexcept { return record_; }

 private:
  explicit Event(const std::string& name, const Observation& source) {
    if (source.timestamp_ns == 0 || source.observed_ns == 0) {
      throw std::invalid_argument("Expected positive Unix nanosecond timestamps");
    }
    record_ = {{"eventName", name}, {"body", {{"stringValue", name}}},
               {"timeUnixNano", std::to_string(source.timestamp_ns)},
               {"attributes", nlohmann::json::array()}};
    if (source.observed_ns) {
      record_["observedTimeUnixNano"] = std::to_string(*source.observed_ns);
    }
    append("robot.fleet.id", "stringValue", detail::nonempty(source.execution.fleet_id, "fleet ID"));
    append("robot.id", "stringValue", detail::nonempty(source.execution.robot_id, "robot ID"));
    append("robot.mission.execution.id", "stringValue",
           detail::nonempty(source.execution.execution_id, "execution ID"));
    append("robot.producer.id", "stringValue", detail::nonempty(source.ref.producer_id, "producer ID"));
    append("robot.event.id", "stringValue", detail::nonempty(source.ref.event_id, "event ID"));
  }

  void append(const std::string& key, const char* kind, nlohmann::json value) {
    record_["attributes"].push_back(detail::attribute(key, kind, std::move(value)));
  }

  nlohmann::json record_;
};

inline nlohmann::json encode_logs(const std::vector<Event>& events, const std::string& service_name) {
  detail::nonempty(service_name, "service.name");
  auto resources = nlohmann::json::array();
  if (!events.empty()) {
    auto records = nlohmann::json::array();
    for (const auto& event : events) {
      records.push_back(event.log_record());
    }
    nlohmann::json scope = {
        {"scope", {{"name", "robootel"}, {"version", "0.1.0"}}}, {"logRecords", std::move(records)}};
    auto attributes = nlohmann::json::array({detail::attribute("service.name", "stringValue", service_name)});
    resources.push_back({{"resource", {{"attributes", std::move(attributes)}}},
                         {"scopeLogs", nlohmann::json::array({std::move(scope)})}});
  }
  return {{"resourceLogs", std::move(resources)}};
}

}  // namespace robootel
