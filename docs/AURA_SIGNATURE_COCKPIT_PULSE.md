# Aura Signature Design Language — Cockpit & Pulse (staging candidate)

Design principles: automotive craftsmanship, instrumentation precision, effortless software usability.
Original Ajebo Fix identity: midnight #060B14, titanium #101C2C, electric blue #008EF0,
cyan #38C8FF, platinum #DCE3EB. Green/amber/red remain functional care statuses.

The Pulse uses the exact existing transparent health emblem as its SVG image substrate;
an independently animated highlight follows the heartbeat. Public landing and actual app
startup use a single cycle (not a forced delay); Rina repeats only while its existing
busy state is true. Idle is static; reduced-motion and print omit highlights.
The shield is retained in existing corporate and account branding.

Phase 1: public experience, login, navigation accents, owner vehicle/garage hero,
Rina presence. Professional screens and records keep their light working surfaces and
existing controls. No new dependencies, paid services, data, migrations, routes, roles,
fake telemetry, or vehicle illustrations. Future vehicle imagery requires generation-
specific reviewed Blender assets. Do not merge or release to production until approved.

Validation: verify the landing, mobile sign-in, navigational interactions and Rina
busy/reduced-motion modes; run existing UI and authorization checks. Keep the controlled
pilot staging fixture isolation and deployment settings. Rollback by restoring the prior
staging commit; production remains independent.
