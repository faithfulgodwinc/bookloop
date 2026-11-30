"""SQLite data layer: schema (SRS Section 5.5), seed loading and Reset Demo (FR-48).

All durable state lives here, never only in session state (NFR-10).
All writes use parameterised queries (NFR-13).
"""
from __future__ import annotations

import csv
import json
import random
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from app import config

WAT = timezone(timedelta(hours=1))  # Africa/Lagos has no DST
_init_lock = threading.Lock()


def now() -> datetime:
    return datetime.now(WAT).replace(microsecond=0, tzinfo=None)


def iso(dt: datetime | None) -> str | None:
    return dt.strftime("%Y-%m-%dT%H:%M:%S") if dt else None


def now_iso() -> str:
    return iso(now())


def parse(ts: str | None) -> datetime | None:
    return datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S") if ts else None


def connect() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


ACTIVE_ORDER_STATES = ("reserved_unpaid", "payment_pending", "paid_simulated",
                       "dropped_at_school", "collected", "disputed", "refund_pending")

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS Schools (
    school_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL, state TEXT NOT NULL, lga TEXT NOT NULL, cluster_id TEXT NOT NULL,
    pickup_point_label TEXT, pickup_hours TEXT, admin_user_id INTEGER,
    verified INTEGER NOT NULL DEFAULT 1 CHECK (verified IN (0,1)),
    lat REAL, lon REAL
);
CREATE TABLE IF NOT EXISTS Users (
    user_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('student','school_admin','recycler','platform_admin','sponsor')),
    phone TEXT UNIQUE, email TEXT UNIQUE, password_hash TEXT NOT NULL,
    school_id INTEGER REFERENCES Schools(school_id),
    class_level TEXT, state TEXT,
    gender TEXT CHECK (gender IN ('female','male','prefer_not_to_say')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active','badge_pending','badge_verified','badge_rejected','suspended')),
    badge_reason TEXT, badge_decided_at TEXT,
    provider_recipient_code TEXT,
    home_state TEXT, home_lga TEXT, saved_lat REAL, saved_lon REAL,
    rating_avg REAL DEFAULT 0, rating_count INTEGER DEFAULT 0,
    loop_points_balance INTEGER DEFAULT 0,
    failed_logins INTEGER DEFAULT 0, locked_until TEXT,
    payout_note TEXT, listing_rights_suspended INTEGER DEFAULT 0,
    is_demo INTEGER DEFAULT 0, created_at TEXT NOT NULL,
    CHECK (phone IS NOT NULL OR email IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS Books (
    book_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL, author TEXT, subject TEXT NOT NULL, class_level TEXT NOT NULL,
    exam_tag TEXT NOT NULL DEFAULT 'None' CHECK (exam_tag IN ('WAEC','NECO','JAMB','None')),
    publisher TEXT, edition_year INTEGER, isbn TEXT, new_price_ngn INTEGER,
    est_weight_kg REAL DEFAULT 0.45,
    catalogue_status TEXT NOT NULL DEFAULT 'verified' CHECK (catalogue_status IN ('verified','unverified')),
    cover_path TEXT
);
CREATE TABLE IF NOT EXISTS Listings (
    listing_id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES Books(book_id),
    seller_id INTEGER NOT NULL REFERENCES Users(user_id),
    school_id INTEGER REFERENCES Schools(school_id),
    pickup_school_id INTEGER NOT NULL REFERENCES Schools(school_id),
    photo_paths TEXT NOT NULL,
    q_cover INTEGER, q_spine INTEGER, q_missing_pages INTEGER, q_writing INTEGER,
    q_water INTEGER, q_readable INTEGER,
    health_score INTEGER CHECK (health_score BETWEEN 0 AND 100),
    triage TEXT CHECK (triage IN ('Resell','Repair/Donate','Recycle')),
    predicted_price_ngn INTEGER, price_reasons TEXT, asking_price_ngn INTEGER,
    price_source TEXT DEFAULT 'rule', is_donation INTEGER DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('draft','live','paused','reserved','sold','expired','withdrawn','recycle_routed','suspended')),
    girls_first_until TEXT, photo_hash TEXT, borderline_flag INTEGER DEFAULT 0,
    renewed INTEGER DEFAULT 0, expiry_warned INTEGER DEFAULT 0,
    created_at TEXT NOT NULL, expires_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_listings_status ON Listings(status);
CREATE INDEX IF NOT EXISTS ix_listings_book ON Listings(book_id);
CREATE TABLE IF NOT EXISTS Orders (
    order_id INTEGER PRIMARY KEY,
    listing_id INTEGER NOT NULL REFERENCES Listings(listing_id),
    buyer_id INTEGER NOT NULL REFERENCES Users(user_id),
    seller_id INTEGER NOT NULL REFERENCES Users(user_id),
    price_ngn INTEGER NOT NULL, commission_ngn INTEGER NOT NULL,
    school_fee_ngn INTEGER NOT NULL DEFAULT 0, seller_credit_ngn INTEGER NOT NULL,
    voucher_ngn INTEGER NOT NULL DEFAULT 0, buyer_pays_ngn INTEGER NOT NULL,
    sponsor_funded INTEGER NOT NULL DEFAULT 0 CHECK (sponsor_funded IN (0,1)),
    sponsor_id INTEGER REFERENCES Users(user_id),
    pickup_school_id INTEGER NOT NULL REFERENCES Schools(school_id),
    pickup_code TEXT NOT NULL,
    status TEXT NOT NULL,
    payment_reference TEXT UNIQUE,
    distance_km REAL,
    buyer_location_source TEXT CHECK (buyer_location_source IN ('school','browser','manual','none')),
    girls_first_reservation INTEGER DEFAULT 0,
    condition_result TEXT,
    rated_by_buyer INTEGER DEFAULT 0, rated_by_seller INTEGER DEFAULT 0,
    is_seed_history INTEGER DEFAULT 0,
    created_at TEXT NOT NULL, reserved_until TEXT, paid_at TEXT, dropped_at TEXT,
    collected_at TEXT, completed_at TEXT,
    CHECK (buyer_id != seller_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_orders_active_listing ON Orders(listing_id)
    WHERE status IN {ACTIVE_ORDER_STATES};
CREATE TABLE IF NOT EXISTS OrderHistory (
    entry_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES Orders(order_id),
    from_status TEXT, to_status TEXT NOT NULL, actor_id INTEGER, note TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS Payments (
    payment_id INTEGER PRIMARY KEY,
    order_id INTEGER REFERENCES Orders(order_id),
    reference TEXT NOT NULL UNIQUE,
    provider TEXT NOT NULL DEFAULT 'simulated', mode TEXT NOT NULL DEFAULT 'simulated',
    amount_kobo INTEGER NOT NULL, currency TEXT NOT NULL DEFAULT 'NGN',
    status TEXT NOT NULL CHECK (status IN ('simulated_pending','simulated_success','simulated_failed','refunded_simulated','partially_refunded_simulated','refund_simulated_pending')),
    refunded_kobo INTEGER NOT NULL DEFAULT 0, refund_reason TEXT,
    payer_kind TEXT NOT NULL DEFAULT 'buyer',
    channel TEXT DEFAULT 'simulated', paid_at TEXT, verified_at TEXT, raw_status TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS Payouts (
    payout_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL UNIQUE REFERENCES Orders(order_id),
    seller_id INTEGER NOT NULL REFERENCES Users(user_id),
    amount_ngn INTEGER NOT NULL, mode TEXT NOT NULL DEFAULT 'simulated',
    status TEXT NOT NULL CHECK (status IN ('payout_simulated_pending','payout_simulated_recorded','payout_simulated_reversed')),
    provider_transfer_code TEXT, provider_recipient_code TEXT, failure_reason TEXT,
    created_at TEXT NOT NULL, sent_at TEXT
);
CREATE TABLE IF NOT EXISTS Recyclers (
    recycler_id INTEGER PRIMARY KEY,
    business_name TEXT NOT NULL, contact_name TEXT, phone TEXT, state TEXT,
    clusters_served TEXT, rate_per_kg_ngn INTEGER DEFAULT {config.DEFAULT_RECYCLER_RATE_PER_KG},
    verified INTEGER DEFAULT 0, suspended INTEGER DEFAULT 0,
    lat REAL, lon REAL, verification_note TEXT,
    user_id INTEGER REFERENCES Users(user_id)
);
CREATE TABLE IF NOT EXISTS RecyclePickups (
    pickup_id INTEGER PRIMARY KEY,
    cluster_id TEXT NOT NULL,
    recycler_id INTEGER REFERENCES Recyclers(recycler_id),
    school_id INTEGER REFERENCES Schools(school_id),
    status TEXT NOT NULL CHECK (status IN ('pooled','scheduled','collected','weighed','paid')),
    scheduled_date TEXT, alt_date_proposed INTEGER DEFAULT 0, confirmed_by TEXT,
    est_kg REAL DEFAULT 0, actual_kg REAL, quote_ngn INTEGER, paid_ngn INTEGER,
    payment_reference TEXT, is_seed_history INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS RecycleItems (
    item_id INTEGER PRIMARY KEY,
    pickup_id INTEGER NOT NULL REFERENCES RecyclePickups(pickup_id),
    listing_id INTEGER REFERENCES Listings(listing_id),
    book_id INTEGER REFERENCES Books(book_id),
    contributor_id INTEGER NOT NULL REFERENCES Users(user_id),
    est_kg REAL NOT NULL, points_awarded INTEGER DEFAULT 0,
    recycler_choice_reason TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS LoopPoints (
    entry_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES Users(user_id),
    delta INTEGER NOT NULL,
    reason TEXT NOT NULL CHECK (reason IN ('sale_complete','buy_complete','donate','recycle','first_listing','voucher_spend','expiry','reversal','fee_waiver')),
    ref_type TEXT, ref_id INTEGER, created_at TEXT NOT NULL, expires_at TEXT
);
CREATE TABLE IF NOT EXISTS Notifications (
    notification_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES Users(user_id),
    event TEXT NOT NULL, message TEXT NOT NULL, payload TEXT,
    is_read INTEGER DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS AuditLog (
    log_id INTEGER PRIMARY KEY,
    actor_id INTEGER, action TEXT NOT NULL, ref_type TEXT, ref_id INTEGER,
    reason TEXT, created_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON AuditLog
BEGIN SELECT RAISE(ABORT, 'Audit log rows are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON AuditLog
BEGIN SELECT RAISE(ABORT, 'Audit log rows are append-only'); END;
CREATE TABLE IF NOT EXISTS AdminQueue (
    item_id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL, ref_type TEXT, ref_id INTEGER, detail TEXT,
    status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL, resolved_at TEXT, resolved_by INTEGER
);
CREATE TABLE IF NOT EXISTS Ratings (
    rating_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES Orders(order_id),
    rater_id INTEGER NOT NULL REFERENCES Users(user_id),
    ratee_id INTEGER NOT NULL REFERENCES Users(user_id),
    stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5), tag TEXT, created_at TEXT NOT NULL,
    UNIQUE (order_id, rater_id)
);
CREATE TABLE IF NOT EXISTS Disputes (
    dispute_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES Orders(order_id),
    opened_by INTEGER NOT NULL REFERENCES Users(user_id),
    reason TEXT NOT NULL, prior_status TEXT, status TEXT NOT NULL DEFAULT 'open',
    resolution TEXT, resolution_note TEXT, resolved_by INTEGER, created_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS Wishlist (
    wish_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES Users(user_id),
    book_id INTEGER REFERENCES Books(book_id),
    filters_json TEXT, state TEXT, max_price INTEGER, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS SponsorLedger (
    entry_id INTEGER PRIMARY KEY,
    sponsor_id INTEGER NOT NULL REFERENCES Users(user_id),
    delta_ngn INTEGER NOT NULL, reason TEXT NOT NULL, order_id INTEGER, payment_reference TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS GirlsFirstLog (
    log_id INTEGER PRIMARY KEY,
    listing_id INTEGER NOT NULL, event TEXT NOT NULL, user_id INTEGER, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS Settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ImpactSnapshots (
    snapshot_id INTEGER PRIMARY KEY, taken_at TEXT NOT NULL, payload_json TEXT NOT NULL
);
"""

TABLES = ["PickupHelpers", "ImpactSnapshots", "Settings", "GirlsFirstLog", "SponsorLedger", "Wishlist",
          "Disputes", "Ratings", "AdminQueue", "AuditLog", "Notifications", "LoopPoints",
          "RecycleItems", "RecyclePickups", "Payouts", "Payments", "OrderHistory", "Orders",
          "Listings", "Recyclers", "Books", "Users", "Schools"]


def _read_csv(name: str) -> list[dict]:
    with open(config.DATA_DIR / name, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _none(v):
    return None if v in ("", None) else v


def db_ready() -> bool:
    if not config.DB_PATH.exists():
        return False
    try:
        with connect() as conn:
            n = conn.execute("SELECT COUNT(*) FROM Books").fetchone()[0]
        return n > 0
    except sqlite3.Error:
        return False


def init_db(force: bool = False, mode: str | None = None) -> None:
    """Create schema and load data on first run (or when force=True).

    mode "pilot": real-testing mode - only the book catalogue and the labelled one-tap demo
    accounts. No schools, listings, people or history: testers add their own.
    mode "demo": the full sample dataset that reproduces the Appendix E baseline.
    """
    mode = mode or config.DEFAULT_DATA_MODE
    with _init_lock:
        if not force and db_ready():
            with connect() as conn:
                migrate(conn)  # upgrade a live database in place, keeping its data
            return
        conn = connect()
        try:
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("DROP TRIGGER IF EXISTS audit_no_update")
            conn.execute("DROP TRIGGER IF EXISTS audit_no_delete")
            for t in TABLES:
                conn.execute(f"DROP TABLE IF EXISTS {t}")
            conn.executescript(SCHEMA)
            if mode == "pilot":
                load_pilot(conn)
            else:
                load_seed(conn)
            conn.execute("INSERT OR REPLACE INTO Settings VALUES ('data_mode', ?)", (mode,))
            conn.execute("INSERT OR REPLACE INTO Settings VALUES ('data_since', ?)", (now_iso(),))
            migrate(conn)
            conn.commit()
            conn.execute("PRAGMA foreign_keys = ON")
        finally:
            conn.close()


def reset_demo(mode: str = "demo") -> None:
    """FR-48: drop and re-load. "demo" restores the Appendix E baseline; "pilot" starts an
    empty real-testing pilot."""
    init_db(force=True, mode=mode)


def data_mode() -> str:
    try:
        with connect() as conn:
            r = conn.execute("SELECT value FROM Settings WHERE key='data_mode'").fetchone()
        return r[0] if r else "demo"
    except sqlite3.Error:
        return config.DEFAULT_DATA_MODE


def data_since() -> str | None:
    try:
        with connect() as conn:
            r = conn.execute("SELECT value FROM Settings WHERE key='data_since'").fetchone()
        return r[0] if r else None
    except sqlite3.Error:
        return None


def _load_books(conn) -> None:
    for r in _read_csv("seed_books.csv"):
        conn.execute(
            """INSERT INTO Books (book_id, title, author, subject, class_level, exam_tag,
               publisher, edition_year, isbn, new_price_ngn, est_weight_kg, catalogue_status,
               cover_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (int(r["book_id"]), r["title"], r["author"], r["subject"], r["class_level"],
             r["exam_tag"], r["publisher"], int(r["edition_year"]), r["isbn"],
             int(r["new_price_ngn"]), float(r["est_weight_kg"]), "verified",
             r["cover_path"]))


def load_pilot(conn: sqlite3.Connection) -> None:
    """Real-testing pilot: catalogue + labelled demo login doors only (FR-03, FR-69)."""
    t0 = now()
    _load_books(conn)
    for r in _read_csv("seed_users.csv"):
        if not int(r["is_demo"]):
            continue
        conn.execute(
            """INSERT INTO Users (user_id, full_name, role, phone, email, password_hash,
               school_id, class_level, state, gender, status, is_demo, created_at)
               VALUES (?,?,?,?,?,?,NULL,?,?,?, 'active', 1, ?)""",
            (int(r["user_id"]), r["full_name"], r["role"], None, r["email"],
             r["password_hash"], _none(r["class_level"]), r["state"], r["gender"], iso(t0)))
    conn.execute("INSERT INTO Settings VALUES ('commission_pct', ?)", (str(config.COMMISSION_PCT),))
    conn.execute("INSERT INTO AuditLog (actor_id, action, reason, created_at) VALUES (NULL,?,?,?)",
                 ("reset_pilot", "Pilot started: catalogue and demo accounts only", iso(t0)))


# --------------------------------------------------------------------------------------
# Seed loading. Seed CSVs carry relative day offsets so the demo always looks current.
# --------------------------------------------------------------------------------------

def load_seed(conn: sqlite3.Connection) -> None:
    t0 = now()
    rnd = random.Random(42)

    for r in _read_csv("seed_schools.csv"):
        conn.execute(
            "INSERT INTO Schools VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (int(r["school_id"]), r["name"], r["state"], r["lga"], r["cluster_id"],
             r["pickup_point_label"], r["pickup_hours"], None, int(r["verified"]),
             float(r["lat"]), float(r["lon"])))

    for r in _read_csv("seed_users.csv"):
        created = t0 - timedelta(days=int(r["created_days_ago"]))
        conn.execute(
            """INSERT INTO Users (user_id, full_name, role, phone, email, password_hash,
               school_id, class_level, state, gender, status, home_state, home_lga,
               is_demo, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (int(r["user_id"]), r["full_name"], r["role"], _none(r["phone"]), r["email"],
             r["password_hash"], _none(r["school_id"]) and int(r["school_id"]),
             _none(r["class_level"]), r["state"], r["gender"], r["status"],
             r["state"], _none(r["home_lga"]), int(r["is_demo"]), iso(created)))
    for r in _read_csv("seed_schools.csv"):
        if _none(r["admin_user_id"]):
            conn.execute("UPDATE Schools SET admin_user_id=? WHERE school_id=?",
                         (int(r["admin_user_id"]), int(r["school_id"])))

    for r in _read_csv("seed_recyclers.csv"):
        conn.execute(
            """INSERT INTO Recyclers (recycler_id, business_name, contact_name, phone, state,
               clusters_served, rate_per_kg_ngn, verified, suspended, lat, lon,
               verification_note, user_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (int(r["recycler_id"]), r["business_name"], r["contact_name"], r["phone"],
             r["state"], r["clusters_served"], int(r["rate_per_kg_ngn"]), int(r["verified"]),
             0, float(r["lat"]), float(r["lon"]), r["verification_note"],
             _none(r["user_id"]) and int(r["user_id"])))

    _load_books(conn)

    for r in _read_csv("seed_listings.csv"):
        created = t0 - timedelta(days=int(r["created_days_ago"]), hours=int(r["created_hour"]))
        gf = None
        if _none(r["girls_first_hours_left"]):
            gf = iso(t0 + timedelta(hours=int(r["girls_first_hours_left"])))
        conn.execute(
            """INSERT INTO Listings (listing_id, book_id, seller_id, school_id, pickup_school_id,
               photo_paths, q_cover, q_spine, q_missing_pages, q_writing, q_water, q_readable,
               health_score, triage, predicted_price_ngn, price_reasons, asking_price_ngn,
               price_source, status, girls_first_until, created_at, expires_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (int(r["listing_id"]), int(r["book_id"]), int(r["seller_id"]), int(r["school_id"]),
             int(r["pickup_school_id"]), r["photo_paths"], int(r["q_cover"]), int(r["q_spine"]),
             int(r["q_missing_pages"]), int(r["q_writing"]), int(r["q_water"]),
             int(r["q_readable"]), int(r["health_score"]), r["triage"],
             _none(r["predicted_price_ngn"]) and int(r["predicted_price_ngn"]),
             r["price_reasons"], _none(r["asking_price_ngn"]) and int(r["asking_price_ngn"]),
             "rule", r["status"], gf, iso(created),
             iso(created + timedelta(days=config.LISTING_LIFETIME_DAYS))))

    _load_history(conn, t0, rnd)

    sponsor = conn.execute("SELECT user_id FROM Users WHERE role='sponsor'").fetchone()
    if sponsor:
        ref = "BL-SIM-SEED-SPONSOR-FUND"
        conn.execute(
            """INSERT INTO Payments (order_id, reference, amount_kobo, status, payer_kind,
               paid_at, verified_at, raw_status, created_at, updated_at)
               VALUES (NULL,?,?,?,?,?,?,?,?,?)""",
            (ref, config.SPONSOR_SEED_FUND_NGN * 100, "simulated_success", "sponsor",
             iso(t0 - timedelta(days=150)), iso(t0 - timedelta(days=150)), "seed",
             iso(t0 - timedelta(days=150)), iso(t0 - timedelta(days=150))))
        conn.execute(
            "INSERT INTO SponsorLedger (sponsor_id, delta_ngn, reason, payment_reference, created_at)"
            " VALUES (?,?,?,?,?)",
            (sponsor["user_id"], config.SPONSOR_SEED_FUND_NGN, "seed fund (simulated)", ref,
             iso(t0 - timedelta(days=150))))
        for o in conn.execute(
                "SELECT order_id, price_ngn, created_at FROM Orders WHERE sponsor_funded=1"):
            conn.execute(
                "INSERT INTO SponsorLedger (sponsor_id, delta_ngn, reason, order_id, created_at)"
                " VALUES (?,?,?,?,?)",
                (sponsor["user_id"], -o["price_ngn"], "Girls First copy funded",
                 o["order_id"], o["created_at"]))
        conn.execute("UPDATE Orders SET sponsor_id=? WHERE sponsor_funded=1",
                     (sponsor["user_id"],))

    # First-listing bonus for every seller who has listed (FR-33)
    for row in conn.execute(
            "SELECT seller_id, MIN(created_at) AS first FROM Listings GROUP BY seller_id"):
        _points(conn, row["seller_id"], config.POINTS_FIRST_LISTING, "first_listing",
                "listing", None, row["first"])

    # Cached balances reconcile to the ledger (TC-16)
    conn.execute(
        """UPDATE Users SET loop_points_balance = COALESCE((SELECT SUM(delta) FROM LoopPoints
           WHERE LoopPoints.user_id = Users.user_id AND (expires_at IS NULL OR expires_at > ?)), 0)""",
        (iso(t0),))
    # Ratings cache
    for u in conn.execute("SELECT DISTINCT ratee_id FROM Ratings").fetchall():
        rows = conn.execute(
            "SELECT stars FROM Ratings WHERE ratee_id=? ORDER BY created_at DESC LIMIT ?",
            (u[0], config.RATING_WINDOW)).fetchall()
        conn.execute("UPDATE Users SET rating_avg=?, rating_count=? WHERE user_id=?",
                     (round(sum(r[0] for r in rows) / len(rows), 1),
                      conn.execute("SELECT COUNT(*) FROM Ratings WHERE ratee_id=?",
                                   (u[0],)).fetchone()[0], u[0]))
    conn.execute("INSERT INTO Settings VALUES ('commission_pct', ?)", (str(config.COMMISSION_PCT),))
    conn.execute("INSERT INTO AuditLog (actor_id, action, reason, created_at) VALUES (NULL,?,?,?)",
                 ("reset_demo", "Database seeded from seed CSVs", iso(t0)))


def _points(conn, user_id, delta, reason, ref_type, ref_id, created_at):
    created = parse(created_at)
    expires = created + timedelta(days=365) if delta > 0 else None
    conn.execute(
        "INSERT INTO LoopPoints (user_id, delta, reason, ref_type, ref_id, created_at, expires_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (user_id, delta, reason, ref_type, ref_id, created_at, iso(expires)))


def _load_history(conn, t0: datetime, rnd: random.Random) -> None:
    """Pre-seeded completed activity (SRS 5.7) so the dashboard opens on Appendix E."""
    for r in _read_csv("seed_history_orders.csv"):
        created = t0 - timedelta(days=int(r["days_ago"]), hours=10)
        completed = created + timedelta(days=3)
        oid = int(r["order_id"])
        price = int(r["price_ngn"])
        commission = int(r["commission_ngn"])
        sponsor = int(r["sponsor_funded"])
        ref = f"BL-SIM-{created:%Y%m%d}-{oid}-SEED{oid:02d}"
        conn.execute(
            """INSERT INTO Orders (order_id, listing_id, buyer_id, seller_id, price_ngn,
               commission_ngn, school_fee_ngn, seller_credit_ngn, voucher_ngn, buyer_pays_ngn,
               sponsor_funded, pickup_school_id, pickup_code, status, payment_reference,
               distance_km, buyer_location_source, girls_first_reservation, condition_result,
               rated_by_buyer, rated_by_seller, is_seed_history, created_at, paid_at,
               dropped_at, collected_at, completed_at)
               VALUES (?,?,?,?,?,?,0,?,0,?,?,?,?,?,?,NULL,'school',?, 'Match',1,1,1,?,?,?,?,?)""",
            (oid, int(r["listing_id"]), int(r["buyer_id"]), int(r["seller_id"]), price,
             commission, price - commission, 0 if sponsor else price, sponsor,
             int(r["pickup_school_id"]), r["pickup_code"], "completed", ref,
             int(r["girls_first_reservation"]), iso(created), iso(created + timedelta(minutes=5)),
             iso(created + timedelta(days=1)), iso(completed), iso(completed)))
        if int(r["girls_first_reservation"]):
            conn.execute("UPDATE Listings SET girls_first_until=? WHERE listing_id=?",
                         (iso(created + timedelta(hours=20)), int(r["listing_id"])))
            conn.execute(
                "INSERT INTO GirlsFirstLog (listing_id, event, user_id, created_at) VALUES (?,?,?,?)",
                (int(r["listing_id"]), "reserved_in_window", int(r["buyer_id"]), iso(created)))
        conn.execute(
            """INSERT INTO Payments (order_id, reference, amount_kobo, status, payer_kind, paid_at,
               verified_at, raw_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (oid, ref, price * 100, "simulated_success", "sponsor" if sponsor else "buyer",
             iso(created), iso(created), "seed", iso(created), iso(created)))
        conn.execute(
            """INSERT INTO Payouts (order_id, seller_id, amount_ngn, status, created_at, sent_at)
               VALUES (?,?,?,?,?,?)""",
            (oid, int(r["seller_id"]), price - commission, "payout_simulated_recorded",
             iso(completed), iso(completed)))
        for st_ in ("reserved_unpaid", "payment_pending", "paid_simulated", "dropped_at_school",
                    "collected", "completed", "payout_simulated_recorded"):
            conn.execute(
                "INSERT INTO OrderHistory (order_id, from_status, to_status, note, created_at)"
                " VALUES (?,?,?,?,?)", (oid, None, st_, "seed history", iso(completed)))
        _points(conn, int(r["seller_id"]), config.POINTS_SALE, "sale_complete", "order", oid,
                iso(completed))
        _points(conn, int(r["buyer_id"]), config.POINTS_BUY, "buy_complete", "order", oid,
                iso(completed))
        for rater, ratee in ((int(r["buyer_id"]), int(r["seller_id"])),
                             (int(r["seller_id"]), int(r["buyer_id"]))):
            conn.execute(
                "INSERT INTO Ratings (order_id, rater_id, ratee_id, stars, tag, created_at)"
                " VALUES (?,?,?,?,?,?)",
                (oid, rater, ratee, rnd.choice([4, 5, 5, 5]), "As described", iso(completed)))

    for r in _read_csv("seed_recycle_pickups.csv"):
        created = t0 - timedelta(days=int(r["days_ago"]))
        sched = _none(r["scheduled_days_ago"])
        conn.execute(
            """INSERT INTO RecyclePickups (pickup_id, cluster_id, recycler_id, school_id, status,
               scheduled_date, est_kg, actual_kg, quote_ngn, paid_ngn, payment_reference,
               is_seed_history, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (int(r["pickup_id"]), r["cluster_id"], int(r["recycler_id"]), int(r["school_id"]),
             r["status"], iso(t0 - timedelta(days=int(sched))) if sched else None,
             float(r["est_kg"]), _none(r["actual_kg"]) and float(r["actual_kg"]),
             _none(r["quote_ngn"]) and int(r["quote_ngn"]),
             _none(r["paid_ngn"]) and int(r["paid_ngn"]),
             _none(r["payment_reference"]), int(r["is_seed_history"]), iso(created)))
        if r["status"] == "paid" and _none(r["paid_ngn"]):
            conn.execute(
                """INSERT INTO Payments (order_id, reference, amount_kobo, status, payer_kind,
                   paid_at, verified_at, raw_status, created_at, updated_at)
                   VALUES (NULL,?,?,?,?,?,?,?,?,?)""",
                (r["payment_reference"], int(r["paid_ngn"]) * 100, "simulated_success",
                 "recycler", iso(created), iso(created), "seed", iso(created), iso(created)))

    weighed = {int(r["pickup_id"]) for r in _read_csv("seed_recycle_pickups.csv")
               if r["status"] in ("weighed", "paid")}
    for r in _read_csv("seed_recycle_items.csv"):
        created = t0 - timedelta(days=int(r["days_ago"]))
        pid = int(r["pickup_id"])
        pts = config.POINTS_RECYCLE_PER_BOOK if pid in weighed else 0
        cur = conn.execute(
            """INSERT INTO RecycleItems (pickup_id, listing_id, book_id, contributor_id, est_kg,
               points_awarded, created_at) VALUES (?,?,?,?,?,?,?)""",
            (pid, _none(r["listing_id"]) and int(r["listing_id"]),
             _none(r["book_id"]) and int(r["book_id"]), int(r["contributor_id"]),
             float(r["est_kg"]), pts, iso(created)))
        if pts:
            _points(conn, int(r["contributor_id"]), pts, "recycle", "recycle_item",
                    cur.lastrowid, iso(created + timedelta(days=2)))


def json_list(text: str | None) -> list:
    try:
        return json.loads(text) if text else []
    except (ValueError, TypeError):
        return []


def backup_zip() -> bytes:
    """Admin backup: a consistent copy of the database plus every uploaded photo, as a zip."""
    import io
    import tempfile
    import zipfile

    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        snap = f"{tmp}/bookloop.db"
        src = connect()
        dst = sqlite3.connect(snap)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, "bookloop.db")
            if config.UPLOADS_DIR.exists():
                for p in config.UPLOADS_DIR.iterdir():
                    if p.is_file():
                        z.write(p, f"uploads/{p.name}")
    return buf.getvalue()


# --------------------------------------------------------------------------------------
# Migrations: additive and idempotent, so a live database upgrades in place on deploy.
# Never drop or rewrite existing data here.
# --------------------------------------------------------------------------------------

def _columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def migrate(conn: sqlite3.Connection) -> None:
    # v2: pickup points can be community hubs, not only schools
    if "kind" not in _columns(conn, "Schools"):
        conn.execute("ALTER TABLE Schools ADD COLUMN kind TEXT NOT NULL DEFAULT 'school'")
    # v2: several helpers per pickup point (librarian, prefects, volunteers)
    conn.execute("""CREATE TABLE IF NOT EXISTS PickupHelpers (
        helper_id INTEGER PRIMARY KEY,
        school_id INTEGER NOT NULL REFERENCES Schools(school_id),
        user_id INTEGER NOT NULL REFERENCES Users(user_id),
        added_by INTEGER, created_at TEXT NOT NULL,
        UNIQUE (school_id, user_id))""")
    # v2: handover mode recorded on each order (staffed desk or self-service)
    if "handover_mode" not in _columns(conn, "Orders"):
        conn.execute("ALTER TABLE Orders ADD COLUMN handover_mode TEXT")
    if "drop_reminded" not in _columns(conn, "Orders"):
        conn.execute("ALTER TABLE Orders ADD COLUMN drop_reminded INTEGER DEFAULT 0")
    if "code_attempts" not in _columns(conn, "Orders"):
        conn.execute("ALTER TABLE Orders ADD COLUMN code_attempts INTEGER DEFAULT 0")
    conn.execute("INSERT OR IGNORE INTO Settings VALUES ('school_fee_pct', ?)",
                 (str(config.SCHOOL_FEE_PCT),))
    conn.execute("INSERT OR IGNORE INTO Settings VALUES ('schema_version', '2')")
    conn.execute("UPDATE Settings SET value='2' WHERE key='schema_version'")
