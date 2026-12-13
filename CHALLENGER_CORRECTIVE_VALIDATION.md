# Challenger-001 corrective validation
Research only. Do not change frozen Champion-001, train from unqualified records,
relax certification, or place wagers. Each step answers a different question:

1. **Middle-confidence calibration.** Compare predicted-side confidence to the observed rate in five-point bands from 50% to 80%. Below the minimum, show counts only. Fit any shrinkage on earlier data, not on the same holdout used to check it.
2. **Home court.** Replay the same holdout events with the same pregame inputs and the home weight disabled. Require verified true home venues (exclude neutral sites), and compare Brier and log loss. This measures the effect on the tested predictions; it does not assume home advantage is too high.
3. **Props and matchup features.** Compare identical held-out props with and without the defensive context. Count only verified availability/rotation, point-in-time matchup data, and verified feature ablation. Retain existing role, rest, possession, and market checks; a plausible matchup never replaces a verified player workload.
4. **Same game.** Separate mathematically incompatible legs from correlated legs needing a joint forecast and a combined DraftKings price. Never multiply marginal probabilities as if dependent legs were independent; the audit does not certify any ticket.
5. **Reverse movement.** Context only, not expected value, a stand-alone pick, or evidence that professional bettors caused the move.
6. **Market benchmark.** Compare model and no-vig DraftKings probabilities on the identical two-sided contracts. Use quotes available at prediction time as the decision benchmark and score closing separately. Never use a cross-line, cross-book, or three-way pair as a binary reference.

The out-of-sample scorecard's new paired diagnostics conservatively use one
observation per event per sport/market/model group; events with ambiguous or
multiple candidate rows are left out of these diagnostics. Inputs must be checked
by the existing independent review process. Boolean review flags alone do not
authenticate a sportsbook quote, a replay, or a source. Synthetic tests verify
code behavior and do not establish real-world predictive improvement.
