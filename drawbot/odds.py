"""Transparent decimal-odds arithmetic and conservative research rankings."""
from __future__ import annotations

from datetime import datetime, timezone
import math


def utc_timestamp(value: str | datetime) -> datetime:
    """Parse an explicitly timezone-aware timestamp and convert to UTC."""
    result = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Timestamp must include a timezone (use UTC with Z or +00:00)")
    return result.astimezone(timezone.utc)


def decimal_odds(value) -> float:
    if isinstance(value, bool):
        raise ValueError("Decimal odds must be a finite number greater than 1")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Decimal odds must be a finite number greater than 1") from exc
    if not math.isfinite(result) or result <= 1:
        raise ValueError("Decimal odds must be a finite number greater than 1")
    return result


def metrics(probability: float, odds) -> dict:
    if isinstance(probability, bool):
        raise ValueError("Probability must lie between 0 and 1")
    try:
        p = float(probability)
    except (TypeError, ValueError) as exc:
        raise ValueError("Probability must lie between 0 and 1") from exc
    if not math.isfinite(p) or not 0 <= p <= 1:
        raise ValueError("Probability must lie between 0 and 1")
    price = decimal_odds(odds)
    return {"break_even_probability": 1 / price, "edge": p - 1 / price,
            "expected_return": p * price - 1}


def market_probabilities(home, draw, away) -> dict:
    implied = [1 / decimal_odds(x) for x in (home, draw, away)]
    total = sum(implied)
    return {"home": implied[0] / total, "draw": implied[1] / total,
            "away": implied[2] / total, "overround": total - 1}


def price_is_fresh(prediction: dict, now: datetime | None = None, max_age_hours: float = 24) -> bool:
    try:
        price = decimal_odds(prediction.get("odds_draw"))
        del price
        collected = utc_timestamp(prediction["odds_timestamp"])
        generated = utc_timestamp(prediction["generated_at"])
        kickoff = utc_timestamp(prediction["kickoff"])
        reference = utc_timestamp(now) if now is not None else datetime.now(timezone.utc)
        age = (reference - collected).total_seconds()
        return bool(str(prediction.get("bookmaker", "")).strip()) and collected <= generated < kickoff and 0 <= age <= max_age_hours * 3600
    except (ValueError, TypeError, KeyError):
        return False


def forecast_is_fresh(prediction: dict, now: datetime | None = None, max_age_hours: float = 24) -> bool:
    """An odds-only revision does not renew the age of the model probability."""
    try:
        generated = utc_timestamp(prediction.get("probability_generated_at", prediction["generated_at"]))
        revision = utc_timestamp(prediction["generated_at"])
        reference = utc_timestamp(now) if now is not None else datetime.now(timezone.utc)
        age = (reference - generated).total_seconds()
        return generated <= revision and 0 <= age <= max_age_hours * 3600
    except (ValueError, TypeError, KeyError):
        return False


def rank_predictions(predictions: list[dict], now: datetime | None = None) -> dict:
    reference = utc_timestamp(now) if now is not None else datetime.now(timezone.utc)
    likely, value = [], []
    for original in predictions:
        p = dict(original)
        if utc_timestamp(p["kickoff"]) <= reference or p.get("settlement_status") in {"SETTLED", "VOID"}:
            continue
        p["odds_fresh"] = price_is_fresh(p, reference)
        p["probability_fresh"] = forecast_is_fresh(p, reference)
        p.update({"break_even_probability": None, "edge": None, "expected_return": None})
        if p.get("odds_draw") is not None:
            p.update(metrics(p["probability"], p["odds_draw"]))
        likely.append(p)
        reliability = str(p.get("reliability", "unknown")).lower()
        if (p["odds_fresh"] and p["probability_fresh"] and p["expected_return"] > 0 and p.get("status") == "RESEARCH"
                and reliability not in {"unknown", "insufficient", "unsupported", "stale"}
                and not p.get("withhold", False)):
            value.append(p)
    likely.sort(key=lambda p: (-p["probability"], p["kickoff"], p["fixture_id"]))
    value.sort(key=lambda p: (-p["expected_return"], -p["probability"], p["fixture_id"]))
    return {"most_likely_draws": likely, "best_estimated_value": value}
