#include <iostream>

#include "robootel/telemetry.hpp"

int main() {
  using robootel::Event;
  using robootel::EventRef;
  using robootel::Outcome;
  const robootel::Execution execution{"fleet", "amr-1", "job-42"};
  const EventRef fault{"drive", "fault-1"};
  const auto start = Event::mission_started({execution, {"control", "start"}, 100});
  const auto close = Event::mission_completed(
      {execution, {"control", "close"}, 300, 310}, Outcome::timed_out, 0.125, fault);
  const auto evidence = Event::fault_raised(
      {execution, fault, 290, 350}, "drive", "drive_timeout", "drive-1");
  std::cout << robootel::encode_logs({start, close, evidence}, "native-demo").dump(2) << '\n';
}
