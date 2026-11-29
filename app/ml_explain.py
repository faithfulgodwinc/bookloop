"""Plain-language reasons for every model output (FR-16, FR-40, ML-01/02 explainability).

Fixed phrase tables: students never see raw feature weights.
"""
from __future__ import annotations

from app import config


# ---- ML-02 price reasons -------------------------------------------------------

def health_phrase(score: int) -> str:
    if score >= 90:
        return f"Very good condition (score {score})"
    if score >= config.HEALTH_RESELL_MIN:
        return f"Good condition (score {score})"
    return f"Fair condition - needs repair (score {score})"


def demand_phrase(label: str, class_level: str, subject: str, state: str) -> str:
    level = class_level.split(" ")[0] if class_level else ""
    level = {"Primary": "Primary", "JSS": "JSS", "SSS": "SSS"}.get(level, level)
    if label == "High":
        return f"High demand for {level} {subject} in {state}"
    if label == "Low":
        return f"Lower demand for {level} {subject} in {state} right now"
    return f"Steady demand for {level} {subject} in {state}"


def edition_phrase(edition_year: int, current_year: int) -> str:
    age = current_year - int(edition_year)
    if age <= 3:
        return "Edition is recent - within 3 years"
    if age <= 6:
        return f"{edition_year} edition - a newer edition may exist"
    return f"{edition_year} edition - newer editions exist"


def price_reasons(score: int, demand_label: str, class_level: str, subject: str, state: str,
                  edition_year: int, current_year: int) -> list[str]:
    return [health_phrase(score),
            demand_phrase(demand_label, class_level, subject, state),
            edition_phrase(edition_year, current_year)]


# ---- ML-01 forecast drivers ------------------------------------------------------

# feature -> (phrase when value is high, phrase when value is low)
DRIVER_PHRASES = {
    "live_listings": ("Plenty of used copies already listed ({v:.0f} live)",
                      "Few used copies available locally ({v:.0f} live)"),
    "completed_orders": ("Strong recent sales in this subject ({v:.0f} orders)",
                         "Few recent orders in this subject ({v:.0f})"),
    "term_multiplier": ("Start of the school year - book buying peaks",
                        "Late in the school year - buying slows"),
    "core_subject": ("Core subject - every class needs it",
                     "Elective subject - smaller classes"),
    "students_proxy": ("Large student base in this state",
                       "Smaller student base in this state"),
    "priority_index": ("High education-need region in the supplied data",
                       "Lower education-need region in the supplied data"),
    "gender_gap_secondary": ("Wide gender gap in secondary enrolment",
                             "Narrow gender gap in secondary enrolment"),
    "lays": ("Learning-adjusted schooling is higher here",
             "Low learning-adjusted years of school (LAYS)"),
}


def driver_phrase(feature: str, value: float, high: bool) -> str:
    hi, lo = DRIVER_PHRASES.get(feature, (feature, feature))
    return (hi if high else lo).format(v=value)
