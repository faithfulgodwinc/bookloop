"""ML inference layer (SRS Section 6). Training lives in the notebook; the app only infers.

Every model has a rule fallback with the same inputs and outputs (NFR-24), so the app
never breaks when a model file is missing (Section 11.3) - no user-facing error, it logs.
"""
from __future__ import annotations

import csv
import logging
import math
from datetime import date
from functools import lru_cache

from app import config, ml_explain, rules

log = logging.getLogger("bookloop.ml")

MODEL_FILES = {"price": "model_price.pkl", "triage": "model_triage.pkl",
               "demand": "model_demand.pkl"}
DEMAND_ORD = {"Low": 0, "Medium": 1, "High": 2}

PRICE_FEATURES = (["new_price_ngn", "health_score", "edition_age", "class_ord", "demand_ord",
                   "seller_rating", "days_since_term_start"]
                  + [f"subj_{s}" for s in config.SUBJECTS])
TRIAGE_FEATURES = ([k for k, _q, _o in config.HEALTH_QUESTIONS]
                   + ["health_score", "edition_age"]
                   + [f"grp_{g}" for g in config.SUBJECT_GROUP_ORDER])
DEMAND_FEATURES = ["priority_index", "gender_gap_secondary", "lays", "live_listings",
                   "completed_orders", "term_multiplier", "core_subject", "students_proxy"]

# Demo assumption: active student accounts per state at pilot scale (documented in the
# notebook). Used only as the denominator of the "orders per 100 students" proxy.
STATE_STUDENT_PROXY = {"Lagos": 120, "Kano": 80, "Rivers": 40, "FCT": 40, "Imo": 40, "Oyo": 30}
CORE_GROUPS = {"English", "Mathematics", "Sciences", config.EXAM_GROUP}


@lru_cache(maxsize=None)
def load_model(name: str):
    path = config.DATA_DIR / MODEL_FILES[name]
    if not path.exists():
        log.warning("Model %s not found - running on rules", name)
        return None
    try:
        import joblib
        return joblib.load(path)
    except Exception:  # noqa: BLE001 - any load failure means rule fallback
        log.exception("Model %s failed to load - running on rules", name)
        return None


def models_status() -> dict:
    return {name: load_model(name) is not None for name in MODEL_FILES}


# ---- Calendar helpers -------------------------------------------------------------

def term_of(d: date) -> int:
    return 1 if d.month >= 9 else (2 if d.month <= 4 else 3)


def term_start(d: date) -> date:
    t = term_of(d)
    if t == 1:
        return date(d.year, 9, 1)
    if t == 2:
        return date(d.year, 1, 1)
    return date(d.year, 5, 1)


# ---- Dataset context (priority index from the notebook) --------------------------

# Fallback values are the Section 5.2 figures; the notebook is the verification.
_FALLBACK_CONTEXT = {"priority_index": 0.5, "gender_gap_secondary": 37.17 - 33.98,
                     "lays": 5.04, "source": "fallback (notebook output not found)"}


@lru_cache(maxsize=1)
def dataset_context() -> dict:
    path = config.CLEAN_DIR / "priority_index.csv"
    if not path.exists():
        return dict(_FALLBACK_CONTEXT)
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        row = next((r for r in rows if r.get("region", "").lower() == "nigeria"), None)
        row = row or next((r for r in rows if "sub-saharan" in r.get("region", "").lower()),
                          None)
        if not row:
            return dict(_FALLBACK_CONTEXT)
        ctx = dict(_FALLBACK_CONTEXT)
        for k in ("priority_index", "gender_gap_secondary", "lays"):
            try:
                if row.get(k) not in (None, ""):
                    ctx[k] = float(row[k])
            except ValueError:
                pass
        ctx["source"] = f"notebook priority index ({row['region']})"
        return ctx
    except OSError:
        return dict(_FALLBACK_CONTEXT)


# ---- ML-02 Fair Price Predictor --------------------------------------------------

def price_feature_row(new_price: int, score: int, edition_year: int, subject: str,
                      class_level: str, demand_label: str, seller_rating: float,
                      days_since_term_start: int, current_year: int) -> dict:
    row = {"new_price_ngn": float(new_price), "health_score": float(score),
           "edition_age": float(max(0, current_year - int(edition_year))),
           "class_ord": float(config.class_ordinal(class_level)),
           "demand_ord": float(DEMAND_ORD.get(demand_label, 1)),
           "seller_rating": float(seller_rating or 4.0),
           "days_since_term_start": float(days_since_term_start)}
    for s in config.SUBJECTS:
        row[f"subj_{s}"] = 1.0 if s == subject else 0.0
    return row


def predict_price(*, new_price: int, score: int, edition_year: int, subject: str,
                  class_level: str, state: str, demand_label: str = "Medium",
                  seller_rating: float = 4.0, today: date | None = None) -> dict:
    """FR-16/FR-18: price, interval, three reasons, and which path priced it."""
    today = today or date.today()
    tri = rules.triage(score)
    reasons = ml_explain.price_reasons(score, demand_label, class_level, subject, state,
                                       edition_year, today.year)
    rule_p = rules.rule_price(new_price, score, edition_year, today.year)
    result = {"price": rule_p, "interval": None, "reasons": reasons, "source": "rule",
              "band": rules.price_band(new_price, tri)}
    if tri == config.TRIAGE_RECYCLE:
        result["price"] = 0
        return result
    bundle = load_model("price")
    if bundle is None:
        return result
    try:
        row = price_feature_row(new_price, score, edition_year, subject, class_level,
                                demand_label, seller_rating,
                                (today - term_start(today)).days, today.year)
        x = [[row[f] for f in bundle["features"]]]
        pred = float(bundle["model"].predict(x)[0])
        std = float(bundle.get("resid_std", 0))
        if bundle.get("target") == "ratio_of_new_price":
            pred *= new_price
            std = float(bundle.get("resid_std_ratio", 0)) * new_price
        if pred <= 0 or (2 * std) > config.PRICE_MAX_INTERVAL_PCT * pred:
            return result  # low confidence -> rule price (FR-18)
        result.update(price=rules.clamp_to_band(pred, new_price, tri),
                      interval=(rules.round_to(pred - std), rules.round_to(pred + std)),
                      source="model")
    except Exception:  # noqa: BLE001
        log.exception("Price model failed - using rule price")
    return result


# ---- ML-03 Triage Classifier ----------------------------------------------------

def triage_feature_row(points: dict, score: int, edition_age: int, subject: str,
                       exam_tag: str | None = None) -> dict:
    row = {k: float(points[k]) for k, _q, _o in config.HEALTH_QUESTIONS}
    row["health_score"] = float(score)
    row["edition_age"] = float(edition_age)
    grp = config.subject_group(subject, exam_tag)
    for g in config.SUBJECT_GROUP_ORDER:
        row[f"grp_{g}"] = 1.0 if g == grp else 0.0
    return row


def triage_check(points: dict, score: int, edition_age: int, subject: str,
                 exam_tag: str | None = None) -> dict:
    """FR-14: classifier check. The rule band always wins for publishing."""
    bundle = load_model("triage")
    if bundle is None:
        return rules.triage_check_rule(points, score)
    try:
        row = triage_feature_row(points, score, edition_age, subject, exam_tag)
        x = [[row[f] for f in bundle["features"]]]
        model = bundle["model"]
        proba = model.predict_proba(x)[0]
        classes = list(model.classes_)
        best = int(proba.argmax())
        max_p = float(proba[best])
        return {"predicted": classes[best],
                "probabilities": {c: round(float(p), 3) for c, p in zip(classes, proba)},
                "borderline": max_p < 0.60 or rules.near_threshold(score),
                "source": "model"}
    except Exception:  # noqa: BLE001
        log.exception("Triage model failed - rule only")
        return rules.triage_check_rule(points, score)


# ---- ML-01 Demand Forecast ----------------------------------------------------

def demand_feature_row(cell: dict, ctx: dict, term_multiplier: float) -> dict:
    return {"priority_index": ctx["priority_index"],
            "gender_gap_secondary": ctx["gender_gap_secondary"], "lays": ctx["lays"],
            "live_listings": float(cell["live_listings"]),
            "completed_orders": float(cell["completed_orders"]),
            "term_multiplier": float(term_multiplier),
            "core_subject": 1.0 if cell["group"] in CORE_GROUPS else 0.0,
            "students_proxy": float(STATE_STUDENT_PROXY.get(cell["state"], 30))}


def orders_per_100(row: dict) -> float:
    return row["completed_orders"] * row["term_multiplier"] / row["students_proxy"] * 100


def tercile_labels(values: list[float]) -> list[str]:
    """Training-label rule: top third High, middle Medium, bottom Low."""
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return []
    lo_cut = ordered[max(0, math.ceil(n / 3) - 1)]
    hi_cut = ordered[max(0, math.ceil(2 * n / 3) - 1)]
    return ["High" if v > hi_cut else ("Medium" if v > lo_cut else "Low") for v in values]


def listings_needed(label: str, completed_orders: int, live: int, term_multiplier: float) -> int:
    """Documented demo rule: expected next-term demand minus live supply."""
    factor = {"High": 1.3, "Medium": 1.0, "Low": 0.7}[label]
    expected = completed_orders * term_multiplier * factor + {"High": 4, "Medium": 2,
                                                              "Low": 1}[label]
    return max(0, int(math.ceil(expected - live)))


def forecast_cells(cells: list[dict], today: date | None = None) -> dict:
    """cells: [{state, group, live_listings, completed_orders}] -> labelled cells."""
    today = today or date.today()
    ctx = dataset_context()
    tm = config.TERM_MULTIPLIER[term_of(today)]
    rows = [demand_feature_row(c, ctx, tm) for c in cells]
    bundle = load_model("demand")
    source = "rule"
    labels = None
    if bundle is not None:
        try:
            x = [[r[f] for f in bundle["features"]] for r in rows]
            labels = list(bundle["model"].predict(x))
            source = "model"
        except Exception:  # noqa: BLE001
            log.exception("Demand model failed - rule-based forecast")
    if labels is None:
        labels = tercile_labels([orders_per_100(r) for r in rows])

    importances = (bundle or {}).get("importances") or {
        "live_listings": 0.4, "completed_orders": 0.4, "core_subject": 0.1,
        "students_proxy": 0.1}
    stats = (bundle or {}).get("feature_stats") or {}
    out = []
    for cell, row, label in zip(cells, rows, labels):
        scored = []
        for f, imp in importances.items():
            if imp <= 0 or f not in row:
                continue
            mean, std = stats.get(f, (None, None)) if stats else (None, None)
            if mean is None:
                vals = [r[f] for r in rows]
                mean = sum(vals) / len(vals)
                std = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
            z = (row[f] - mean) / std if std else 0.0
            scored.append((imp * max(abs(z), 0.25), f, z))
        scored.sort(reverse=True)
        drivers = [ml_explain.driver_phrase(f, row[f], z >= 0) for _s, f, z in scored[:2]]
        out.append({**cell, "label": label, "drivers": drivers,
                    "needed": listings_needed(label, cell["completed_orders"],
                                              cell["live_listings"], tm)})
    return {"cells": out, "source": source, "context": ctx, "term_multiplier": tm}
