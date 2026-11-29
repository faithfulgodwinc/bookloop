"""Rule tests: TC-01 to TC-04, TC-15, TC-33 and helper maths (Section 11.2)."""
import math

import pytest

from app import config, location, ml, rules
from tests.conftest import BEST, WORST


def pts(cover, spine, missing, writing, water, readable):
    return {"q_cover": cover, "q_spine": spine, "q_missing_pages": missing,
            "q_writing": writing, "q_water": water, "q_readable": readable}


def test_tc01_perfect_book():
    score = rules.health_score(BEST)
    assert score == 100
    assert rules.triage(score) == "Resell"
    low, high = rules.price_band(7500, "Resell")
    assert (low, high) == (2250, 3750)  # 30-50% of new


def test_tc02_destroyed_book():
    score = rules.health_score(WORST)
    assert score == 4  # heavy pen is 4 points; every other answer is 0
    assert rules.triage(score) == "Recycle"
    assert rules.price_band(7500, "Recycle") == (0, 0)
    assert rules.rule_price(7500, score, 2022, 2026) == 0


@pytest.mark.parametrize("answers,expected_score,expected", [
    (pts(15, 15, 20, 4, 8, 8), 70, "Resell"),
    (pts(15, 7, 20, 4, 8, 15), 69, "Repair/Donate"),
    (pts(0, 0, 20, 4, 8, 8), 40, "Repair/Donate"),
    (pts(15, 0, 0, 4, 20, 0), 39, "Recycle"),
])
def test_tc03_boundaries(answers, expected_score, expected):
    score = rules.health_score(answers)
    assert score == expected_score
    assert rules.triage(score) == expected


def test_tc04_price_outside_band_blocked():
    new = 7500
    assert not rules.price_in_band(int(new * 0.6), new, "Resell")
    msg = rules.price_out_of_band_message(new, "Resell")
    assert msg == ("For a fair used price, this book must be listed between ₦2,250 and "
                   "₦3,750. That keeps it 50-70% cheaper than new.")
    assert rules.price_in_band(3400, new, "Resell")
    lo, hi = rules.price_band(new, "Repair/Donate")
    assert (lo, hi) == (750, 2250)


def test_fr18_rule_price():
    # score 95 (0.50) x recent edition (1.0) -> 3750
    assert rules.rule_price(7500, 95, 2024, 2026) == 3750
    # score 84 (0.45) x 5-year-old edition (0.9) -> 3037.5 -> 3050 (nearest N50)
    assert rules.rule_price(7500, 84, 2021, 2026) == 3050
    # score 72 (0.40) x old edition (0.8) -> 2400
    assert rules.rule_price(7500, 72, 2016, 2026) == 2400
    # repair band 0.20 -> 1500 inside 10-30%
    assert rules.rule_price(7500, 50, 2024, 2026) == 1500


def test_unknown_answer_rejected():
    with pytest.raises(ValueError):
        rules.health_score({**BEST, "q_cover": "Shiny"})


def test_tc15_price_fallback_when_model_missing(no_models):
    res = ml.predict_price(new_price=7500, score=95, edition_year=2024, subject="Mathematics",
                           class_level="SSS 1", state="Lagos", demand_label="High")
    assert res["source"] == "rule"
    assert res["price"] == 3750
    assert len(res["reasons"]) == 3


def test_triage_fallback_has_no_borderline_flag(no_models):
    out = ml.triage_check(rules.answer_points(BEST), 100, 2, "Mathematics")
    assert out == {"predicted": "Resell", "probabilities": None, "borderline": False,
                   "source": "rule"}


def test_split_matches_appendix_d1():
    s = rules.split_price(3400, 8, 0)
    assert s == {"price_ngn": 3400, "commission_ngn": 272, "school_fee_ngn": 0,
                 "seller_credit_ngn": 3128}


def test_round_half_up_for_dashboard():
    assert rules.round_half_up(506.25, 1) == 506.3
    assert rules.round_half_up(38.25, 1) == 38.3


def _hand_haversine(a, b):
    r = 6371.0088
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(h), math.sqrt(1 - h))


@pytest.mark.parametrize("a,b", [
    ((6.6195, 3.3655), (6.6018, 3.3515)),   # Agidingbi -> Ikeja
    ((6.6195, 3.3655), (6.4541, 3.3947)),   # Agidingbi -> Lagos Island
    ((12.0000, 8.5500), (12.0050, 8.5180)),  # Nassarawa -> Fagge
])
def test_tc33_distance_hand_check(a, b):
    assert abs(location.distance_km(a, b) - _hand_haversine(a, b)) < 0.2


def test_distance_labels():
    assert location.distance_text(0.3) == "Same school area"
    assert location.distance_text(1.24) == "1.2 km - Very close"
    assert location.distance_text(2.46) == "2.5 km"
    assert location.distance_text(18.4) == "18 km"
    assert location.range_label(1.9) == "Under 2 km"
    assert location.range_label(2.5) == "2 to 5 km"
    assert location.range_label(26) == "Over 25 km"
    assert location.distance_km(None, (1, 1)) is None
    assert location.round_browser_coord(6.601849) == 6.602


def test_no_travel_time_wording():
    for km in (0.1, 1.5, 4, 12, 60):
        text = location.distance_text(km)
        assert "min" not in text and "drive" not in text and "road" not in text


def test_tercile_labels_rule():
    labels = ml.tercile_labels([0, 1, 2, 3, 4, 5])
    assert labels == ["Low", "Low", "Medium", "Medium", "High", "High"]


def test_config_constants_present():
    assert config.COMMISSION_PCT == 8 and config.SCHOOL_FEE_PCT == 0
    assert config.CO2_KG_PER_KG_PAPER == 1.8
    assert config.POOL_THRESHOLD_KG == 20 and config.POOL_MAX_AGE_DAYS == 14
    assert config.GIRLS_FIRST_HOURS == 48
