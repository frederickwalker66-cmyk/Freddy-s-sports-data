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
