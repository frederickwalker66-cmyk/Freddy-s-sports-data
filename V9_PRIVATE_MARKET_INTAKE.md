# V9 private market ledger intake — deployment gate

The existing moneyline archive remains unchanged. The new additive SQLite tables accept NBA full-game spreads, totals, props and supported statistical combos. Public GitHub is not a suitable place for private signed evidence or licensed raw provider records.

The operator-controlled private runner must maintain a persistent owner-only database outside Git checkouts (initially a private copy of NBA_FORWARD_RESEARCH.sqlite). A separate trusted forecast evidence service and outcome evidence service must deliver signed JSONL receipts using distinct externally provisioned keys. Supply keys through a private secret manager as FREDDYS_FORECAST_VERIFIER_KEY_HEX and FREDDYS_OUTCOME_VERIFIER_KEY_HEX. Do not put keys in commands, source, public artifacts or logs.

The private runner can invoke:
```
python v9_market_receipt_intake.py --private-db /private/ledger.sqlite --forecasts /private/forecasts.jsonl --outcomes /private/outcomes.jsonl
```

Each batch is atomic, preserves original forecasts, rejects conflicting replay and invalid receipts, and outputs aggregate counts only. Empty batches are not evidence of live collection. A conflict requires audit before retry. Outcome receipts require a separate verifier and 48h maturity. No bookmaker settlement or external source authenticity is established merely by fixture success.

Deployment blockers: provision private persistent storage and independent source services; authenticate model artifact and raw feature provenance; establish separate trust domains and receipt delivery; test real-source end-to-end ingestion; verify licensed data handling; schedule this command in the private runner. Do not schedule public uploads. No training promotion, wager, paid call, or Champion-001 change. Until verified, production status is HOLD.

The private intake now evaluates each market/model/artifact independently, rechecks signatures, hashes and settlement grades, and reports counts. Brier, log loss, descriptive flat-unit ROI and Wilson intervals remain withheld until 500 binary grades per group. Closing-line value, chronological holdout, externally verified prices and model promotion remain HOLD; no synthetic observations or certified bets are generated. Private execution and external custody are still required.
