"""Deterministic rules: Health Score (FR-11/12), triage (FR-13), price bands (FR-17),
rule price (FR-18), and rule fallbacks for every model (NFR-24). No Streamlit imports."""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal

from app import config


def round_half_up(x: float, ndigits: int = 0) -> float:
    q = Decimal(1).scaleb(-ndigits)
    return float(Decimal(str(x)).quantize(q, rounding=ROUND_HALF_UP))


def round_to(x: float, step: int = config.PRICE_ROUND_TO) -> int:
    return int(round_half_up(x / step) * step)


# ---- Health Score -------------------------------------------------------------

def answer_points(answers: dict) -> dict:
    """Map {q_key: answer label or points} to {q_key: points}. Raises on unknown answers."""
    out = {}
    for key, _q, options in config.HEALTH_QUESTIONS:
        val = answers[key]
        if isinstance(val, (int, float)):
            pts = int(val)
            if pts not in [p for _, p in options]:
                raise ValueError(f"{key}: {pts} is not a valid point value")
        else:
            lookup = dict(options)
            if val not in lookup:
                raise ValueError(f"{key}: unknown answer {val!r}")
            pts = lookup[val]
        out[key] = pts
    return out


def health_score(answers: dict) -> int:
    """FR-12: sum of the six answers, 0-100."""
    return int(sum(answer_points(answers).values()))


def triage(score: int) -> str:
    """FR-13 fixed thresholds."""
    if score >= config.HEALTH_RESELL_MIN:
        return config.TRIAGE_RESELL
    if score >= config.HEALTH_REPAIR_MIN:
        return config.TRIAGE_REPAIR
    return config.TRIAGE_RECYCLE


def band_label(score: int) -> str:
    return config.BAND_LABELS[triage(score)]


def score_text(score: int) -> str:
    """Numbers always with words (Section 7.5)."""
    return f"Score {score} - {band_label(score)}"


def answer_label(key: str, points: int) -> str:
    for k, _q, options in config.HEALTH_QUESTIONS:
        if k == key:
            for label, p in options:
                if p == points:
                    return label
    return str(points)


# ---- Price bands and rule price ---------------------------------------------------

def price_band(new_price: int, triage_class: str) -> tuple[int, int]:
    """FR-17: (low, high) allowed asking price in NGN."""
    if triage_class == config.TRIAGE_RESELL:
        lo, hi = config.RESELL_PRICE_MIN_PCT, config.RESELL_PRICE_MAX_PCT
    elif triage_class == config.TRIAGE_REPAIR:
        lo, hi = config.REPAIR_PRICE_MIN_PCT, config.REPAIR_PRICE_MAX_PCT
    else:
        return (0, 0)
    low = int(math.ceil(new_price * lo / config.PRICE_ROUND_TO) * config.PRICE_ROUND_TO)
    high = int(math.floor(new_price * hi / config.PRICE_ROUND_TO) * config.PRICE_ROUND_TO)
    return low, max(low, high)


def price_in_band(price: int, new_price: int, triage_class: str) -> bool:
    low, high = price_band(new_price, triage_class)
    return triage_class != config.TRIAGE_RECYCLE and low <= price <= high


def clamp_to_band(price: float, new_price: int, triage_class: str) -> int:
    low, high = price_band(new_price, triage_class)
    return int(min(max(round_to(price), low), high))


def condition_factor(score: int) -> float:
    for min_score, factor in config.CONDITION_FACTORS:
        if score >= min_score:
            return factor
    return 0.0


def edition_factor(edition_age: int) -> float:
    for max_age, factor in config.EDITION_FACTORS:
        if edition_age <= max_age:
            return factor
    return config.EDITION_FACTOR_OLDER


def rule_price(new_price: int, score: int, edition_year: int, current_year: int) -> int:
    """FR-18: new price x condition factor x edition factor, rounded to nearest N50,
    then held inside the FR-17 band."""
    age = max(0, current_year - int(edition_year))
    raw = new_price * condition_factor(score) * edition_factor(age)
    t = triage(score)
    if t == config.TRIAGE_RECYCLE:
        return 0
    return clamp_to_band(raw, new_price, t)


def price_out_of_band_message(new_price: int, triage_class: str) -> str:
    low, high = price_band(new_price, triage_class)
    return (f"For a fair used price, this book must be listed between {naira(low)} and "
            f"{naira(high)}. That keeps it 50-70% cheaper than new.")


def naira(x: float | int | None) -> str:
    if x is None:
        return "-"
    return f"₦{int(round_half_up(x)):,}"


def saving_pct(new_price: int, price: int) -> int:
    if not new_price:
        return 0
    return int(round_half_up((1 - price / new_price) * 100))


# ---- Money split (Section 9.1) ---------------------------------------------------

def split_price(price: int, commission_pct: float = config.COMMISSION_PCT,
                school_fee_pct: float = config.SCHOOL_FEE_PCT) -> dict:
    commission = int(round_half_up(price * commission_pct / 100))
    school_fee = int(round_half_up(price * school_fee_pct / 100))
    return {"price_ngn": price, "commission_ngn": commission, "school_fee_ngn": school_fee,
            "seller_credit_ngn": price - commission - school_fee}


# ---- Triage classifier fallback (ML-03) ----------------------------------------

def triage_check_rule(points: dict, score: int) -> dict:
    """Rule fallback for ML-03: same output shape, no borderline flag (Section 6.3)."""
    return {"predicted": triage(score), "probabilities": None, "borderline": False,
            "source": "rule"}


def near_threshold(score: int, margin: int = 5) -> bool:
    return any(abs(score - t) <= margin
               for t in (config.HEALTH_RESELL_MIN, config.HEALTH_REPAIR_MIN))
