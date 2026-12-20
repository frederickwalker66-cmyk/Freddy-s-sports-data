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

## Defense vs. position

For a contextual NBA prop or combo, add `position` (PG, SG, SF, PF, or C)
and `position_assignment_reviewed: true` to the target player's entry in
the current lineup. It must match the bucket selected by the existing
positional defense evidence. With raw reviewed history, bind the
`target_position_role` to the current `rotation_snapshot_sha256`. With an
assembled `position_defense` block, include that digest,
`target_position_as_of_utc`, and the exact `position_stat`. If the lineup or
role changes after the assignment, the research probability stays HOLD
until the matchup is reviewed again. Team markets and historical training
features are unchanged.

The output compares the opponent's per-possession allowance for that
position and contract with the matched league baseline, and displays the
sample size. It is not an estimate against a named defender or an automatic
increase/decrease to any live pick. Keep multi-position uncertainty on HOLD
rather than guessing a role or counting a player in two buckets.

### Five-position defense breakdown

A contextual prop with a complete reviewed positional history window can
also return `opponent_defense_by_position`. It shows PG, SG, SF, PF, and C
for the exact stat or supported combo, with the opponent and matched league
rates per 100 offensive possessions and each sample size. It uses the same
single aggregation as the selected matchup and does not add features or
modify the forecast. A single-position evidence block cannot fill in other
positions; the breakdown stays on HOLD without the complete reviewed window.
