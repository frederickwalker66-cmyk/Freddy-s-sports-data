# NBA road trips and venue context (Challenger-001 only)

This opt-in NBA moneyline research cohort adds venue context to the existing
rest, congestion, and defense inputs. It does not change the frozen Champion,
the default NBA cohort, pick grading, or production serving.

- Uses the designated home/away identities and an explicit neutral-site flag.
- Counts each team's consecutive prior true-away games in the reviewed 14-day
  window. A home or neutral game breaks the streak. Marks a true home return
  after a nonempty away streak.
- Estimates straight-line miles between the last game venue and the upcoming
  venue (not actual team travel). Measures the time-zone offset difference at
  the same instant, so a seasonal clock change at one venue is not travel.
- Keeps rest days, back-to-backs, and schedule congestion from the v2 schema.
  Missing, contradictory, or future-dated venue evidence excludes the row
  from this cohort rather than assigning it zero travel.

Set `context_version` to `nba_rest_defense_venue_travel_v3`. Preserve all v2
moneyline matchup and historical review fields. Add
`matchup_context.target_venue` and a `venue` on each prior-game entry in the
14-day schedule window. Each venue object supplies `event_id`,
`home_team_id`, `away_team_id`, `neutral_site` (bool), `venue_id`,
`latitude`, `longitude`, `timezone` (IANA zone), `as_of_utc`, and
`source_sha256`. Target venue evidence must be available by the prediction
snapshot; prior venue evidence must be available by its team schedule capture.
Keep the original schedule and venue evidence for review. The schema alone
does not authenticate sources or attest to a team's actual itinerary.

For scheduled research, an independently reviewed JSONL cohort can be staged
in the pinned Actions artifact `nba-travel-reviewed-history`, as
`nba_travel_qualified_history.jsonl`, using the existing workflow's optional
`NBA_TRAVEL_HISTORY_RUN_ID` and `NBA_TRAVEL_HISTORY_SHA256` variables. No
new external data request is added. If no cohort is available, the report
shows HOLD (no model fitted). A research fit still requires at least 200
earlier training and 50 later holdout games; the travel ablation compares
Brier score and log loss on identical holdout games with the same baseline
ridge. This does not establish a sportsbook edge or permit deployment.
