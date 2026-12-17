"""Research-only conditional minutes moments; no fitted probabilities or certification."""
import math

VERSION = "nba_minutes_mixture_v1"
FIELDS = {"blowout_probability", "competitive_minutes", "blowout_minutes",
          "competitive_minutes_variance", "blowout_minutes_variance"}

def minutes_moments(features):
    if not isinstance(features, dict) or set(features) != FIELDS:
        raise ValueError("missing_or_unexpected_minutes_features")
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in features.values()):
        raise ValueError("invalid_minutes_features")
    p, a, b, va, vb = (features[k] for k in (
        "blowout_probability", "competitive_minutes", "blowout_minutes",
        "competitive_minutes_variance", "blowout_minutes_variance"))
    if not (0 <= p <= 1 and 0 <= b <= a <= 48 and
            0 <= va <= a*(48-a) and 0 <= vb <= b*(48-b)):
        raise ValueError("invalid_minutes_range")
    mean = (1-p)*a+p*b
    variance = (1-p)*va+p*vb+p*(1-p)*(a-b)**2
    return mean, variance

def projected_count_moments(features, rate, dispersion=1.0):
    """Conditional count mean=rate*minutes, variance=dispersion*mean.
    Moment approximation only; not a calibrated discrete probability model."""
    if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0
           for v in (rate, dispersion)):
        raise ValueError("invalid_count_parameters")
    m, v = minutes_moments(features)
    return rate*m, dispersion*rate*m+rate**2*v

def simulate_count(features, rate, line, *, trials=20000, seed=42):
    """Research-only Poisson count mixture, regulation only, no fitted calibration.
    Conditional minutes use a bounded three-point moment-matched distribution.
    """
    import random
    minutes_moments(features)
    projected_count_moments(features, rate)
    if rate > 5 or type(line) not in (int,float) or not math.isfinite(line) or line < 0 or line % 1 != .5:
        raise ValueError("invalid_simulation_contract")
    if type(trials) is not int or not 100 <= trials <= 50000 or type(seed) is not int:
        raise ValueError("invalid_simulation_controls")
    rng = random.Random(seed)
    hits = total = 0
    for _ in range(trials):
        prefix = "blowout" if rng.random() < features["blowout_probability"] else "competitive"
        m = features[prefix+"_minutes"]
        v = features[prefix+"_minutes_variance"]
        if 0 < m < 48 and rng.random() < v/(m*(48-m)):
            m = 48 if rng.random() < m/48 else 0
        # Exact Poisson via exponential interarrival times; bounded rate.
        count = 0
        elapsed = rng.expovariate(1)
        while elapsed <= rate*m:
            count += 1
            elapsed += rng.expovariate(1)
        hits += count > line
        total += count
    return {"status": "UNVERIFIED_RESEARCH_DIAGNOSTIC", "trials": trials,
            "over_probability": hits/trials, "mean_count": total/trials,
            "baseline_probability_replaced": False}
