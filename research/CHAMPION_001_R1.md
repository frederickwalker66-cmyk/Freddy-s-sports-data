# Champion-001-R1

This reconstruction covers NBA full-game home moneylines. The archived starter kit compared external probabilities with odds. Its original weights and runner were unavailable. R1 uses the repository's NBA ridge logistic fit and walk-forward Platt calibration. It never edits the original Champion, registers a production model, or places bets.

Run from the repository root with Python 3.12.

```sh
python -m unittest discover -s tests -p test_champion_001_r1.py
python -m research.champion_001_r1 compare quote.json
python -m research.champion_001_r1 build reviewed.jsonl --artifact private-r1.json
python -m research.champion_001_r1 score future.json --artifact private-r1.json --sha256 "$R1_DIGEST"
```

## Inputs and custody

- Compare accepts one JSON object with sport nba, market moneyline, selection home, event_id, snapshot_utc, event_start_utc, model_version, model_probability, draftkings_odds and optional draftkings_away_odds. Use a single contemporaneous quote pair. American odds must be integers. This mode assumes a separately produced probability and cannot establish source authenticity.
- Build accepts the qualified_history schema in challenger_nba_probability.py, one reviewed game per line. Use the base feature schema without context extensions. Require authentic pregame snapshots and settled labels before setting any review flag. At least 200 earlier games and 50 later games are necessary. Day boundaries, unavailable results, class balance or insufficient calibration folds can require more. A blocked build prints the reason and creates no artifact. Never reuse an old output after a blocked build.
- Store the printed baseline_sha256 separately as R1_DIGEST after independent review. The digest covers the fitted model, code fingerprints, event exclusions and input digest. It detects changes against a trusted pin. It cannot authenticate the source of the records. Keep all inputs, outputs and digests in private storage.
- Score uses the existing score_future_event candidate schema and requires a fresh reviewed NBA event with identical feature names. See tests/test_challenger_nba_probability.py for synthetic examples. The model remains research-only even after a successful fit. Reported holdout accuracy requires separate validation against matched no-vig market probabilities before claiming an advantage.
