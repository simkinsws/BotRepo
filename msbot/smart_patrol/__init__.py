"""Smart Patrol V1 (multi-platform patrol with local awareness) - OFFLINE stage 0.

Layers: localize (character -> frozen geometry) -> navigator (verified-region patrol across platforms) -> controller
(existing farm Planner per platform + climb state machine + safety rules) -> ActionSink (MOCK ONLY in this stage).
Disabled by default (SmartPatrolConfig.enabled = False) and not wired to the farm loop or to any input."""
