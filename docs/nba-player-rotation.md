# NBA lineup changes and minutes (Challenger-001 research)

The existing low/base/high player minutes and usage scenarios are tied to a
reviewed NBA rotation snapshot before a scenario sensitivity score can run.
Use `nba_rotation_evidence.version = nba_reviewed_rotation_v1` and provide
`current` (target game, no older than 30 minutes) and `reference` (previous
game within 14 days) objects. Each contains the event ID, team ID, game start,
capture time UTC, source SHA-256, `rotation_coverage_reviewed: true`, and a
`rotation` list of stable `person_id` / `role` entries. Roles are starter,
bench, or out; each packet needs exactly five starters and the same reviewed
roster scope. The prior snapshot must also be captured pregame.

Set `rotation_snapshot_sha256` in the existing player readiness and scenario
blocks to the current packet's source digest. The minutes projection and
usage-scenario review must postdate that packet. A later change forces HOLD
until both are reviewed again. Missing, uncertain, or future data do not fill
as zero or silently change a role. The summary shows bench-to-starter changes,
returning/out teammates, and low/base/high minutes with no automatic boost.
No additional provider calls, model fitting, certification, or changes to
Champion-001. Inputs are review attestations, not independently verified
source truth merely because they meet the schema.
