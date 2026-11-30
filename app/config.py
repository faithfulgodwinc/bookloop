"""BookLoop configuration. Every threshold named in the SRS lives here (NFR-24).

Default values are decisions, not suggestions (SRS conventions). Change them here only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"          # code-shipped data: seed CSVs, covers, models
SOURCE_DIR = DATA_DIR / "source"
CLEAN_DIR = DATA_DIR / "clean"
COVERS_DIR = DATA_DIR / "covers"

# Live data (database + uploaded photos) lives in STORAGE_DIR. On Railway this is the
# persistent volume (set BOOKLOOP_DATA_DIR=/data), so nothing resets on restart or redeploy.
STORAGE_DIR = Path(__import__("os").environ.get("BOOKLOOP_DATA_DIR") or DATA_DIR)
DB_PATH = STORAGE_DIR / "bookloop.db"
UPLOADS_DIR = STORAGE_DIR / "uploads"

import os  # noqa: E402

# "pilot" = real testing: catalogue + demo login doors only, testers add schools and books.
# "demo"  = full sample dataset (Appendix E baseline). Admin can switch with Reset.
DEFAULT_DATA_MODE = os.environ.get("BOOKLOOP_MODE", "demo")
# Separate files: switching the site between judge demo and pilot never touches the other.
if DEFAULT_DATA_MODE == "demo":
    DB_PATH = STORAGE_DIR / "bookloop-demo.db"
CODE_MAX_ATTEMPTS = 5

TIMEZONE = "Africa/Lagos"  # WAT, UTC+1
CURRENCY = "NGN"

# ---- Health Score (FR-11, FR-12, FR-13) -------------------------------------
# Each question: list of (label, points). Order = best answer first.
HEALTH_QUESTIONS = [
    ("q_cover", "Is the cover intact?", [("Intact", 15), ("Torn", 7), ("Missing", 0)]),
    ("q_spine", "Does the spine hold all pages?", [("Yes", 15), ("Loose", 7), ("Split", 0)]),
    ("q_missing_pages", "Are any pages missing?",
     [("None", 20), ("1-5 pages", 10), ("More than 5 or a full chapter", 0)]),
    ("q_writing", "Is there writing or highlighting?",
     [("None", 15), ("Light pencil", 10), ("Heavy pen", 4)]),
    ("q_water", "Any water or mould damage?",
     [("None", 20), ("Slight marks", 8), ("Warped or mouldy", 0)]),
    ("q_readable", "Are all chapters readable?", [("Yes", 15), ("Mostly", 8), ("No", 0)]),
]
HEALTH_RESELL_MIN = 70   # 70-100 Good to Resell
HEALTH_REPAIR_MIN = 40   # 40-69 Fair - Repair or Donate; 0-39 End of Life - Recycle

TRIAGE_RESELL = "Resell"
TRIAGE_REPAIR = "Repair/Donate"
TRIAGE_RECYCLE = "Recycle"

BAND_LABELS = {
    TRIAGE_RESELL: "Good to resell",
    TRIAGE_REPAIR: "Fair - repair or donate",
    TRIAGE_RECYCLE: "End of life - recycle",
}

# ---- Price bands (FR-17) and rule price (FR-18) ------------------------------
RESELL_PRICE_MIN_PCT = 0.30
RESELL_PRICE_MAX_PCT = 0.50
REPAIR_PRICE_MIN_PCT = 0.10
REPAIR_PRICE_MAX_PCT = 0.30
PRICE_ROUND_TO = 50
# (min_score, factor) checked top-down
CONDITION_FACTORS = [(90, 0.50), (80, 0.45), (70, 0.40), (40, 0.20)]
# (max_age_years, factor); anything older uses EDITION_FACTOR_OLDER
EDITION_FACTORS = [(3, 1.0), (6, 0.9)]
EDITION_FACTOR_OLDER = 0.8
PRICE_MAX_INTERVAL_PCT = 0.40  # FR-18 / ML-02: wider interval -> rule price

# ---- Money (Section 9.1) -----------------------------------------------------
COMMISSION_PCT = 8          # admin setting, allowed 5-10
COMMISSION_PCT_MIN = 5
COMMISSION_PCT_MAX = 10
SCHOOL_FEE_PCT = 0          # pickup-point handling fee; admin setting 0-4 (production default 4)
SCHOOL_FEE_PCT_MAX = 4

# ---- Pickup points (scaling: schools plus community hubs) -----------------------------
POINT_KINDS = {
    "school": "School",
    "library": "Library",
    "ngo_centre": "NGO centre",
    "place_of_worship": "Place of worship",
    "bookshop": "Bookshop",
    "community_centre": "Community centre",
}
STALLED_HANDOVER_DAYS = 3   # paid but not handed over -> shown to admin as a bottleneck
SELLER_DROP_REMINDER_DAYS = 2
RECYCLER_COORDINATION_FEE_PCT = 10  # Section 9.2

# ---- Orders (FR-23, FR-24) ---------------------------------------------------
PAYMENT_WINDOW_MINUTES = 30
COLLECTION_WINDOW_DAYS = 7
DISPUTE_WINDOW_DAYS = 7

# ---- Listings (FR-10) --------------------------------------------------------
LISTING_LIFETIME_DAYS = 60
LISTING_EXPIRY_WARNING_DAY = 53
PHOTO_MAX_UPLOAD_BYTES = 5 * 1024 * 1024
PHOTO_MAX_BYTES = 300 * 1024
PHOTO_MAX_WIDTH = 1024
PHOTO_MAX_COUNT = 3
DUPLICATE_PHOTO_DAYS = 7

# ---- Recycle (FR-27 to FR-31) -----------------------------------------------
BOOK_EST_WEIGHT_KG = 0.45
DEFAULT_RECYCLER_RATE_PER_KG = 80
POOL_THRESHOLD_KG = 20.0
POOL_MAX_AGE_DAYS = 14
PICKUP_WEEKDAY = 4          # Friday (Monday = 0)
PICKUP_WINDOW = "2-4 pm"
SCHOOL_CLUSTER_BADGE_KG = 100

# ---- Loop Points (FR-33, FR-34, Section 9.3) ---------------------------------
POINTS_SALE = 50
POINTS_BUY = 20
POINTS_DONATE = 30
POINTS_RECYCLE_PER_BOOK = 20
POINTS_FIRST_LISTING = 10
POINTS_VOUCHER_COST = 100
VOUCHER_VALUE_NGN = 100
VOUCHER_MAX_PCT_OF_PRICE = 0.20
POINTS_FEE_WAIVER = 250
POINTS_EXPIRY_MONTHS = 12
POINTS_RECYCLE_MONTHLY_CAP = 500

# ---- Girls First (FR-36 to FR-39) --------------------------------------------
GIRLS_FIRST_HOURS = 48
GIRLS_FIRST_SUPPLY_MAX = 5   # live listings in the cell must be under this
CORE_SUBJECTS = {"English Language", "Mathematics", "Further Mathematics", "Basic Science",
                 "Biology", "Chemistry", "Physics"}
GIRLS_FIRST_EXAM_TAGS = {"WAEC", "JAMB"}
SPONSOR_SEED_FUND_NGN = 50_000

# ---- Impact (Section 10.2) ---------------------------------------------------
# Demo modelling assumption, to be replaced by a sourced lifecycle factor post-hackathon.
CO2_KG_PER_KG_PAPER = 1.8

# ---- Auth (FR-02, FR-67) -----------------------------------------------------
PASSWORD_MIN_LEN = 6
LOGIN_MAX_FAILS = 5
LOGIN_LOCK_MINUTES = 15
SESSION_HOURS = 24
PBKDF2_ITERATIONS = 120_000

# ---- Ratings (FR-43) ---------------------------------------------------------
RATING_WINDOW = 20
MUCH_WORSE_SUSPEND_COUNT = 2
MUCH_WORSE_SUSPEND_DAYS = 90

# ---- Search (FR-19, FR-20, NFR-22) -------------------------------------------
PAGE_SIZE = 20
RADIUS_OPTIONS_KM = [None, 2, 5, 10, 25, 50]   # None = Any distance
SORT_OPTIONS = ["Best match", "Nearest first", "Lowest price", "Highest Health Score"]
EXAM_TAGS = ["WAEC", "NECO", "JAMB", "None"]

# ---- Curriculum --------------------------------------------------------------
STATES = ["Lagos", "Oyo", "Kano", "Rivers", "FCT", "Imo"]
CLASS_LEVELS = ([f"Primary {i}" for i in range(1, 7)] + [f"JSS {i}" for i in range(1, 4)]
                + [f"SSS {i}" for i in range(1, 4)])
SUBJECTS = ["English Language", "Mathematics", "Basic Science", "Basic Technology",
            "Social Studies", "Civic Education", "Agricultural Science", "Biology", "Chemistry",
            "Physics", "Further Mathematics", "Economics", "Government",
            "Literature in English", "CRS/IRS", "Computer Studies", "Business Studies",
            "Accounting", "Geography", "Hausa", "Igbo", "Yoruba"]
SUBJECT_GROUPS = {
    "English": ["English Language"],
    "Mathematics": ["Mathematics", "Further Mathematics"],
    "Sciences": ["Basic Science", "Biology", "Chemistry", "Physics", "Agricultural Science"],
    "Social sciences": ["Social Studies", "Civic Education", "Government", "Geography",
                        "Economics"],
    "Business and technology": ["Business Studies", "Accounting", "Computer Studies",
                                "Basic Technology"],
    "Arts": ["Literature in English", "CRS/IRS"],
    "Nigerian languages": ["Hausa", "Igbo", "Yoruba"],
}
EXAM_GROUP = "Exam preparation"
SUBJECT_GROUP_ORDER = list(SUBJECT_GROUPS) + [EXAM_GROUP]


def subject_group(subject: str, exam_tag: str | None = None) -> str:
    if exam_tag in ("WAEC", "JAMB", "NECO"):
        return EXAM_GROUP
    for group, subjects in SUBJECT_GROUPS.items():
        if subject in subjects:
            return group
    return "Social sciences"


def class_ordinal(class_level: str | None) -> int:
    try:
        return CLASS_LEVELS.index(class_level) + 1
    except ValueError:
        return 10


# Nigerian school terms (approximate). Term 1 Sep-Dec, Term 2 Jan-Apr, Term 3 May-Aug.
TERM_MULTIPLIER = {1: 1.2, 2: 1.0, 3: 0.8}  # ML-01 seasonality assumption

# ---- Fixed copy (Section 7.4, FR-23, FR-41, FR-54) ---------------------------
SIM_LABEL = ("Simulated checkout - prototype only. No real money moves and no card "
             "details are collected.")
SIM_PAYOUT_LABEL = "Simulated payout - prototype only. No real money was sent."
IMPACT_FOOTNOTE = ("Prices are demo seed data. CO2 is a modelled estimate, not a "
                   "measurement.")
CO2_METHOD = ("Modelled estimate using 1.8 kg CO2e per kg of paper kept out of "
              "burning/landfill and new production. Not a measurement.")
ACCESS_DENIED = "You do not have access to this page."
GENERIC_ERROR = ("Something went wrong on our side. Your information is saved - go back "
                 "and try again.")
