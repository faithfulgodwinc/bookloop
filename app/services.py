"""Service layer - the internal API contract (SRS Section 8.5).

Listings, orders, pickups, recycle, points, impact, forecast, notifications, admin.
No Streamlit imports: every function is testable with pytest.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import math
import re
import secrets
import time
from datetime import date, datetime, timedelta

from app import config, db, location, ml, rules
from app.db import iso, now, now_iso, parse

log = logging.getLogger("bookloop.services")


class ServiceError(Exception):
    """A handled, user-facing error. The message is plain-language copy."""


class DuplicateEmail(ServiceError):
    pass


# ======================================================================================
# Passwords and accounts (FR-01 to FR-04, FR-65 to FR-70, NFR-11)
# ======================================================================================

def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(),
                                 config.PBKDF2_ITERATIONS).hex()
    return f"pbkdf2_sha256${config.PBKDF2_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, iters, salt, digest = stored.split("$")
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iters)).hex()
        return hmac.compare_digest(test, digest)
    except (ValueError, AttributeError):
        return False


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def valid_email(email: str) -> bool:
    return bool(EMAIL_RE.match((email or "").strip()))


def _user_dict(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d.pop("password_hash", None)  # never leaves the service layer (NFR-11)
    return d


def get_user(user_id: int | None) -> dict | None:
    if not user_id:
        return None
    with db.connect() as conn:
        row = conn.execute(
            """SELECT u.*, s.name AS school_name, s.lat AS school_lat, s.lon AS school_lon,
               s.lga AS school_lga, s.state AS school_state, s.cluster_id
               FROM Users u LEFT JOIN Schools s ON s.school_id = u.school_id
               WHERE u.user_id = ?""", (user_id,)).fetchone()
    return _user_dict(row)


def get_user_by_email(email: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM Users WHERE lower(email) = lower(?)",
                           ((email or "").strip(),)).fetchone()
    return _user_dict(row)


def display_name(user: dict | None) -> str:
    """Public surfaces show first name + last initial for students (FR-35, NFR-18)."""
    if not user:
        return ""
    parts = (user.get("full_name") or "").split()
    if user.get("role") == "student" and len(parts) >= 2:
        return f"{parts[0]} {parts[-1][0]}."
    return user.get("full_name") or ""


def is_access_active(user: dict | None) -> bool:
    """FR-70: suspension is the only access block."""
    return bool(user) and user.get("status") != "suspended"


def badge_text(user: dict) -> str:
    return {"badge_verified": "Verified by school", "badge_pending": "Badge: not yet verified",
            "badge_rejected": "Badge: not verified", "active": "Badge: not yet verified",
            "suspended": "Suspended"}.get(user.get("status"), "Badge: not yet verified")


def register_user(*, full_name: str, role: str, email: str, password: str,
                  school_id: int | None = None, class_level: str | None = None,
                  state: str | None = None, gender: str = "prefer_not_to_say",
                  phone: str | None = None, home_lga: str | None = None,
                  new_school: dict | None = None) -> dict:
    """FR-01/FR-67: instant sign-up. No confirmation of any kind. Active at once.
    new_school {name, state, lga}: the tester's school is not listed yet - add it."""
    full_name = (full_name or "").strip()
    email = (email or "").strip().lower()
    if not full_name:
        raise ServiceError("Please enter your full name.")
    if role not in ("student", "school_admin", "recycler"):
        raise ServiceError("Please choose a role.")
    if not valid_email(email):
        raise ServiceError("Please enter an email address like name@example.com.")
    if len(password or "") < config.PASSWORD_MIN_LEN:
        raise ServiceError(f"Your password needs at least {config.PASSWORD_MIN_LEN} characters.")
    if gender not in ("female", "male", "prefer_not_to_say"):
        gender = "prefer_not_to_say"
    if get_user_by_email(email):
        raise DuplicateEmail("An account already uses this email. Sign in with it instead.")
    created_point = False
    if new_school and not school_id and (new_school.get("name") or "").strip():
        before = {s["school_id"] for s in list_schools()}
        school_id = add_school(name=new_school["name"], state=new_school.get("state"),
                               lga=new_school.get("lga"))["school_id"]
        created_point = school_id not in before
    school = get_school(school_id) if school_id else None
    if school and not state:
        state = school["state"]
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO Users (full_name, role, phone, email, password_hash, school_id,
               class_level, state, gender, status, home_state, home_lga, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (full_name, role, (phone or "").strip() or None, email, hash_password(password),
             school_id, class_level if role == "student" else None, state, gender,
             "badge_pending" if (school_id and role == "student") else "active", state,
             home_lga or (school["lga"] if school else None), now_iso()))
        uid = cur.lastrowid
    log_audit(uid, "register", "user", uid, "Instant sign-up (FR-67)")
    # A self-declared role grants nothing at an existing school: an admin links the host.
    if role == "recycler":
        queue_admin("recycler_request", "user", uid,
                    f"{full_name} signed up as a recycler. Check the business, then link it.")
    if school and role == "school_admin" and not created_point:
        queue_admin("host_request", "user", uid,
                    f"{full_name} asks to host {school['name']}. Link them if genuine.")
    if school and role == "school_admin" and created_point:
        with db.connect() as conn:
            conn.execute("UPDATE Schools SET admin_user_id=? WHERE school_id=?",
                         (uid, school["school_id"]))
        school = get_school(school["school_id"])
    if school and role == "student" and school.get("admin_user_id"):
        notify(school["admin_user_id"], "verification_request",
               {"message": f"{full_name} asked for the Verified by school badge."})
    return get_user(uid)


def demo_admin_blocked(user: dict) -> bool:
    """The demo admin password is public, so it works on sample data only."""
    return bool(user.get("is_demo") and user.get("role") == "platform_admin"
                and db.data_mode() == "pilot")


def login(identifier: str, password: str) -> tuple[dict | None, str | None]:
    """FR-02: email or phone + password. Five failures lock for 15 minutes."""
    ident = (identifier or "").strip()
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM Users WHERE lower(email)=lower(?) OR phone=?",
                           (ident, ident)).fetchone()
        if row is None:
            return None, "We could not find that email and password. Check them and try again."
        if row["locked_until"] and parse(row["locked_until"]) > now():
            mins = max(1, math.ceil((parse(row["locked_until"]) - now()).seconds / 60))
            return None, (f"Too many wrong passwords. Your account is locked for {mins} more "
                          "minutes. Try again then.")
        if not verify_password(password or "", row["password_hash"]):
            fails = (row["failed_logins"] or 0) + 1
            locked = iso(now() + timedelta(minutes=config.LOGIN_LOCK_MINUTES)) \
                if fails >= config.LOGIN_MAX_FAILS else None
            conn.execute("UPDATE Users SET failed_logins=?, locked_until=? WHERE user_id=?",
                         (0 if locked else fails, locked, row["user_id"]))
            if locked:
                return None, ("Too many wrong passwords. Your account is locked for 15 minutes. "
                              "Try again then.")
            return None, "We could not find that email and password. Check them and try again."
        conn.execute("UPDATE Users SET failed_logins=0, locked_until=NULL WHERE user_id=?",
                     (row["user_id"],))
    if demo_admin_blocked(dict(row)):
        return None, "The shared demo admin is switched off while real people use BookLoop."
    if row["status"] == "suspended":
        return None, ("This account is suspended. Contact BookLoop support if you think this "
                      "is a mistake.")
    return get_user(row["user_id"]), None


def update_profile(user_id: int, **fields) -> dict:
    """FR-04. Users can never edit verified status, rating or points here."""
    allowed = {"full_name", "class_level", "school_id", "state", "phone", "home_state",
               "home_lga", "saved_lat", "saved_lon", "payout_note", "gender"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if "phone" in sets:
        sets["phone"] = (sets["phone"] or "").strip() or None
    if not sets:
        return get_user(user_id)
    with db.connect() as conn:
        conn.execute(f"UPDATE Users SET {', '.join(f'{k}=?' for k in sets)} WHERE user_id=?",
                     (*sets.values(), user_id))
    return get_user(user_id)


def change_email(user_id: int, new_email: str) -> str:
    """FR-68: instant change, no confirmation, session stays signed in."""
    new_email = (new_email or "").strip().lower()
    if not valid_email(new_email):
        raise ServiceError("Please enter an email address like name@example.com.")
    other = get_user_by_email(new_email)
    if other and other["user_id"] != user_id:
        raise ServiceError("Another account already uses that email.")
    with db.connect() as conn:
        conn.execute("UPDATE Users SET email=? WHERE user_id=?", (new_email, user_id))
    log_audit(user_id, "email_change", "user", user_id, "Email changed in Profile (FR-68)")
    return f"Your email is now {new_email}"


# ======================================================================================
# Schools, catalogue, buyer location (FR-57, FR-58, FR-62)
# ======================================================================================

def list_schools(verified_only: bool = False) -> list[dict]:
    q = "SELECT * FROM Schools" + (" WHERE verified=1" if verified_only else "") + \
        " ORDER BY state, name"
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(q)]


def add_school(*, name: str, state: str, lga: str, created_by: int | None = None,
               pickup_point_label: str = "Main gate", make_admin: bool = False,
               lat: float | None = None, lon: float | None = None, kind: str = "school",
               pickup_hours: str = "Mon-Fri, 2-4 pm") -> dict:
    """Pilot: a tester adds their own school as a pickup point. It is usable at once and
    shows 'not yet verified' until a Platform Admin checks it (FR-42 style badge, not a gate).
    Coordinates default to the LGA centre (approximate) so distances work straight away."""
    name = (name or "").strip()
    lga = (lga or "").strip()
    if len(name) < 3 or state not in config.STATES or not lga:
        raise ServiceError("Enter the pickup point's name, its state and its LGA.")
    if kind not in config.POINT_KINDS:
        kind = "school"
    with db.connect() as conn:
        dup = conn.execute("SELECT school_id FROM Schools WHERE lower(name)=lower(?) AND state=?",
                           (name, state)).fetchone()
        if dup:
            return get_school(dup[0])
    if lat is None or lon is None:
        lat, lon = location.LGAS.get(state, {}).get(lga, (None, None))
    cluster = f"{state}-{lga}"
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO Schools (name, state, lga, cluster_id, pickup_point_label, pickup_hours,"
            " admin_user_id, verified, lat, lon, kind) VALUES (?,?,?,?,?,?,?,0,?,?,?)",
            (name, state, lga, cluster, pickup_point_label, pickup_hours or "Mon-Fri, 2-4 pm",
             created_by if make_admin else None, lat, lon, kind))
        sid = cur.lastrowid
    log_audit(created_by, "school_added", "school", sid,
              f"{config.POINT_KINDS[kind]}: {name}, {lga}, {state}")
    queue_admin("school_verification", "school", sid,
                f"New {config.POINT_KINDS[kind].lower()} pickup point: {name}, {lga}, {state}. "
                "Check it and its location." + ("" if lat is not None else
                                                 " It has no coordinates yet."))
    return get_school(sid)


# ---- Pickup points: hosts and helpers (scaling beyond one teacher per school) ---------

def point_kind_label(point: dict | None) -> str:
    return config.POINT_KINDS.get((point or {}).get("kind") or "school", "School")


def managed_points(user: dict | None) -> list[dict]:
    """Pickup points this user can run: platform admin -> all; school admin of a point;
    or a helper added to it."""
    if not user:
        return []
    if user.get("role") == "platform_admin":
        return list_schools()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM Schools WHERE admin_user_id=? OR school_id IN "
            "(SELECT school_id FROM PickupHelpers WHERE user_id=?) ORDER BY name",
            (user["user_id"], user["user_id"])).fetchall()
    return [dict(r) for r in rows]


def is_point_host(user: dict, school_id: int) -> bool:
    """Host = the point's School Admin (or platform admin). Hosts manage helpers and badges."""
    if user.get("role") == "platform_admin":
        return True
    point = get_school(school_id) or {}
    return point.get("admin_user_id") == user["user_id"]


def is_point_helper(user: dict, school_id: int) -> bool:
    with db.connect() as conn:
        return bool(conn.execute("SELECT 1 FROM PickupHelpers WHERE school_id=? AND user_id=?",
                                 (school_id, user["user_id"])).fetchone())


def helpers_for(school_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT h.helper_id, h.user_id, h.created_at, u.full_name, u.role, u.email "
            "FROM PickupHelpers h JOIN Users u ON u.user_id=h.user_id WHERE h.school_id=? "
            "ORDER BY h.created_at", (school_id,)).fetchall()
    return [dict(r) for r in rows]


def add_helper(actor: dict, school_id: int, email: str) -> dict:
    if not is_point_host(actor, school_id):
        raise ServiceError("Only this pickup point's host can add helpers.")
    target = get_user_by_email(email)
    if not target:
        raise ServiceError("No account uses that email yet. Ask them to sign up first - it "
                           "takes under a minute.")
    if target.get("status") == "suspended":
        raise ServiceError("That account is suspended.")
    with db.connect() as conn:
        conn.execute("INSERT OR IGNORE INTO PickupHelpers (school_id, user_id, added_by, "
                     "created_at) VALUES (?,?,?,?)",
                     (school_id, target["user_id"], actor["user_id"], now_iso()))
    point = get_school(school_id)
    log_audit(actor["user_id"], "helper_added", "school", school_id, target["email"])
    notify(target["user_id"], "helper_added",
           {"message": f"You are now a pickup helper at {point['name']}. Open 'Pickup point "
                       "desk' to confirm drop-offs and handovers."})
    return target


def remove_helper(actor: dict, school_id: int, user_id: int) -> None:
    if not is_point_host(actor, school_id):
        raise ServiceError("Only this pickup point's host can remove helpers.")
    with db.connect() as conn:
        conn.execute("DELETE FROM PickupHelpers WHERE school_id=? AND user_id=?",
                     (school_id, user_id))
    log_audit(actor["user_id"], "helper_removed", "school", school_id, str(user_id))


def update_point_details(actor: dict, school_id: int, *, pickup_point_label: str,
                         pickup_hours: str) -> None:
    if not is_point_host(actor, school_id):
        raise ServiceError("Only this pickup point's host can change its details.")
    if not (pickup_point_label or "").strip() or not (pickup_hours or "").strip():
        raise ServiceError("Enter where the handover happens and the opening hours.")
    with db.connect() as conn:
        conn.execute("UPDATE Schools SET pickup_point_label=?, pickup_hours=? WHERE school_id=?",
                     (pickup_point_label.strip(), pickup_hours.strip(), school_id))
    log_audit(actor["user_id"], "point_details_changed", "school", school_id,
              f"{pickup_point_label} / {pickup_hours}")


def import_pickup_points(actor: dict, rows: list[dict]) -> dict:
    """Bulk onboarding from a CSV (an NGO network or an education board's school list).
    Columns: name, state, lga, kind (optional), handover_spot (optional), hours (optional),
    lat and lon (optional). Imported points are verified, because an admin uploaded them."""
    if actor.get("role") != "platform_admin":
        raise ServiceError(config.ACCESS_DENIED)
    added, skipped, errors = 0, 0, []
    for i, raw in enumerate(rows, start=2):
        r = {str(k).strip().lower(): (str(v).strip() if v is not None else "")
             for k, v in raw.items()}
        try:
            lat = float(r["lat"]) if r.get("lat") else None
            lon = float(r["lon"]) if r.get("lon") else None
            before = len(list_schools())
            point = add_school(name=r.get("name", ""), state=r.get("state", ""),
                               lga=r.get("lga", ""), created_by=actor["user_id"],
                               pickup_point_label=r.get("handover_spot") or "Main gate",
                               pickup_hours=r.get("hours") or "Mon-Fri, 2-4 pm",
                               kind=r.get("kind") or "school", lat=lat, lon=lon)
            if len(list_schools()) == before:
                skipped += 1
                continue
            with db.connect() as conn:
                conn.execute("UPDATE Schools SET verified=1 WHERE school_id=?",
                             (point["school_id"],))
                conn.execute("UPDATE AdminQueue SET status='resolved', resolved_at=?, "
                             "resolved_by=? WHERE kind='school_verification' AND ref_id=?",
                             (now_iso(), actor["user_id"], point["school_id"]))
            added += 1
        except (ServiceError, ValueError) as exc:
            errors.append(f"Row {i}: {exc}")
    log_audit(actor["user_id"], "pickup_points_imported", "school", None,
              f"{added} added, {skipped} already existed, {len(errors)} errors")
    return {"added": added, "skipped": skipped, "errors": errors}


def link_user_school(actor: dict, user_id: int, school_id: int | None,
                     make_school_admin: bool = False) -> None:
    if actor.get("role") != "platform_admin":
        raise ServiceError(config.ACCESS_DENIED)
    school = get_school(school_id) if school_id else None
    with db.connect() as conn:
        conn.execute("UPDATE Users SET school_id=?, state=COALESCE(?, state) WHERE user_id=?",
                     (school_id, school["state"] if school else None, user_id))
        if make_school_admin and school:
            conn.execute("UPDATE Schools SET admin_user_id=? WHERE school_id=?",
                         (user_id, school_id))
    log_audit(actor["user_id"], "user_school_linked", "user", user_id,
              f"school {school_id}, admin={make_school_admin}")


def get_school(school_id: int | None) -> dict | None:
    if not school_id:
        return None
    with db.connect() as conn:
        r = conn.execute("SELECT * FROM Schools WHERE school_id=?", (school_id,)).fetchone()
    return dict(r) if r else None


def resolve_buyer_location(user: dict | None, session_choice: dict | None = None) -> dict | None:
    """FR-58 priority: school coordinates, browser location, manual state + LGA.
    A location the buyer actively sets this session takes precedence."""
    if session_choice and session_choice.get("lat") is not None:
        return session_choice
    if user:
        if user.get("school_lat") is not None:
            return {"lat": user["school_lat"], "lon": user["school_lon"], "source": "school",
                    "label": user.get("school_name")}
        if user.get("saved_lat") is not None:
            return {"lat": user["saved_lat"], "lon": user["saved_lon"], "source": "browser",
                    "label": "Your saved location"}
        lga = user.get("home_lga")
        st_ = user.get("home_state") or user.get("state")
        if st_ and lga and lga in location.LGAS.get(st_, {}):
            lat, lon = location.LGAS[st_][lga]
            return {"lat": lat, "lon": lon, "source": "manual", "label": f"{lga}, {st_}"}
    return None


def search_catalogue(query: str, limit: int = 15) -> list[dict]:
    words = [w for w in (query or "").lower().split() if w]
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM Books ORDER BY title")]
    if not words:
        return rows[:limit]
    scored = []
    for r in rows:
        hay = f"{r['title']} {r['subject']} {r['class_level']} {r['author']}".lower()
        hits = sum(1 for w in words if w in hay)
        if hits == len(words):
            scored.append((hits, r))
    return [r for _h, r in scored][:limit]


def get_book(book_id: int) -> dict | None:
    with db.connect() as conn:
        r = conn.execute("SELECT * FROM Books WHERE book_id=?", (book_id,)).fetchone()
    return dict(r) if r else None


def add_manual_book(user_id: int, title: str, subject: str, class_level: str,
                    edition_year: int, exam_tag: str = "None") -> dict:
    """FR-05 manual entry: catalogue_status = unverified until an admin approves it.
    New price is a seed-based estimate (median for that class level) until admin sets it."""
    title = (title or "").strip()
    if not title or subject not in config.SUBJECTS or class_level not in config.CLASS_LEVELS:
        raise ServiceError("Please enter the title, subject, class and edition year.")
    with db.connect() as conn:
        prices = sorted(r[0] for r in conn.execute(
            "SELECT new_price_ngn FROM Books WHERE class_level=? AND catalogue_status='verified'",
            (class_level,)))
        est = prices[len(prices) // 2] if prices else 5000
        cur = conn.execute(
            """INSERT INTO Books (title, author, subject, class_level, exam_tag, publisher,
               edition_year, isbn, new_price_ngn, est_weight_kg, catalogue_status)
               VALUES (?,?,?,?,?,?,?,?,?,?, 'unverified')""",
            (title, "Not given", subject, class_level, exam_tag, "Not given", int(edition_year),
             None, est, config.BOOK_EST_WEIGHT_KG))
        bid = cur.lastrowid
    queue_admin("unverified_catalogue", "book", bid,
                f"Seller added '{title}' ({class_level}). Estimated new price {rules.naira(est)}.")
    return get_book(bid)


# ======================================================================================
# Photos (FR-06, NFR-15)
# ======================================================================================

def compress_photo(data: bytes) -> tuple[bytes, str]:
    """JPG/PNG up to 5 MB in; at most 300 KB and 1024 px wide out. Returns (jpeg, hash)."""
    from PIL import Image, UnidentifiedImageError
    if len(data) > config.PHOTO_MAX_UPLOAD_BYTES:
        raise ServiceError("That photo did not upload. Check the file is a JPG or PNG under "
                           "5 MB, then try again.")
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ("JPEG", "PNG"):
            raise ServiceError("That photo did not upload. Check the file is a JPG or PNG "
                               "under 5 MB, then try again.")
        img = img.convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise ServiceError("That photo did not upload. Check the file is a JPG or PNG under "
                           "5 MB, then try again.") from exc
    if img.width > config.PHOTO_MAX_WIDTH:
        img = img.resize((config.PHOTO_MAX_WIDTH,
                          int(img.height * config.PHOTO_MAX_WIDTH / img.width)))
    quality = 85
    while True:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality, optimize=True)
        out = buf.getvalue()
        if len(out) <= config.PHOTO_MAX_BYTES or quality <= 25:
            break
        quality -= 10
    while len(out) > config.PHOTO_MAX_BYTES:
        img = img.resize((int(img.width * 0.8), int(img.height * 0.8)))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality, optimize=True)
        out = buf.getvalue()
    return out, hashlib.sha256(out).hexdigest()


def _save_photos(photos: list[bytes]) -> list[str]:
    config.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    paths = []
    for data in photos:
        name = f"{secrets.token_hex(8)}.jpg"
        (config.UPLOADS_DIR / name).write_bytes(data)
        paths.append(f"uploads/{name}")  # relative to STORAGE_DIR (persistent volume)
    return paths


def duplicate_photo_listing(photo_hash: str) -> dict | None:
    cutoff = iso(now() - timedelta(days=config.DUPLICATE_PHOTO_DAYS))
    with db.connect() as conn:
        r = conn.execute("SELECT listing_id, seller_id FROM Listings WHERE photo_hash=? AND "
                         "created_at>=?", (photo_hash, cutoff)).fetchone()
    return dict(r) if r else None


# ======================================================================================
# Listings - Sell flow (FR-05 to FR-18, FR-27, FR-36, FR-57)
# ======================================================================================

def demand_label_for(state: str, subject: str, exam_tag: str | None) -> str:
    group = config.subject_group(subject, exam_tag)
    for cell in get_forecast()["cells"]:
        if cell["state"] == state and cell["group"] == group:
            return cell["label"]
    return "Medium"


def evaluate_listing(book: dict, answers: dict, seller: dict | None,
                     pickup_school: dict | None) -> dict:
    """Health Score + triage + price + classifier check, all together (NFR-03)."""
    points = rules.answer_points(answers)
    score = sum(points.values())
    tri = rules.triage(score)
    state = (pickup_school or {}).get("state") or (seller or {}).get("state") or "Lagos"
    demand = demand_label_for(state, book["subject"], book["exam_tag"])
    price = ml.predict_price(new_price=book["new_price_ngn"], score=score,
                             edition_year=book["edition_year"], subject=book["subject"],
                             class_level=book["class_level"], state=state,
                             demand_label=demand,
                             seller_rating=(seller or {}).get("rating_avg") or 4.0)
    check = ml.triage_check(points, score, max(0, date.today().year - book["edition_year"]),
                            book["subject"], book["exam_tag"])
    return {"points": points, "score": score, "triage": tri, "band_label": rules.band_label(score),
            "price": price, "classifier": check, "demand_label": demand, "state": state}


def girls_first_eligible_listing(book: dict, tri: str, state: str) -> bool:
    """FR-36/38: core subject or WAEC/JAMB, High demand + low supply cell, Resell only."""
    if tri != config.TRIAGE_RESELL:
        return False
    core = book["subject"] in config.CORE_SUBJECTS or book["exam_tag"] in \
        config.GIRLS_FIRST_EXAM_TAGS
    if not core or config.class_ordinal(book["class_level"]) < config.class_ordinal("Primary 4"):
        return False
    group = config.subject_group(book["subject"], book["exam_tag"])
    for cell in get_forecast()["cells"]:
        if cell["state"] == state and cell["group"] == group:
            return cell["label"] == "High" and cell["live_listings"] < config.GIRLS_FIRST_SUPPLY_MAX
    return False


def create_listing(user: dict, book_id: int, photos: list[bytes], answers: dict,
                   asking_price: int | None, pickup_school_id: int | None = None,
                   donate: bool = False, confirm_duplicate: bool = False) -> dict:
    """FR-05 to FR-08. Returns the listing dict (Appendix C shape)."""
    if not is_access_active(user):
        raise ServiceError("Your account is suspended, so you cannot list books right now.")
    if user.get("listing_rights_suspended"):
        raise ServiceError("Your listing rights are paused while an admin reviews two "
                           "'much worse than described' handovers.")
    book = get_book(book_id)
    if not book:
        raise ServiceError("Please choose your book first.")
    if not photos:
        raise ServiceError("Add a cover photo before you publish.")
    pickup_school_id = pickup_school_id or user.get("school_id")
    school = get_school(pickup_school_id)
    if not school:
        raise ServiceError("Choose a school pickup point for this book. Handover only happens "
                           "at a school.")
    ev = evaluate_listing(book, answers, user, school)
    tri = ev["triage"]
    if tri == config.TRIAGE_RECYCLE:
        raise ServiceError("This book scored below 40, so it cannot be sold. Send it to "
                           "recycling instead.")
    if donate and tri != config.TRIAGE_REPAIR:
        raise ServiceError("Only books in the Repair band can be donated.")
    price = 0 if donate else int(asking_price if asking_price is not None else ev["price"]["price"])
    if not donate and not rules.price_in_band(price, book["new_price_ngn"], tri):
        raise ServiceError(rules.price_out_of_band_message(book["new_price_ngn"], tri))
    compressed = [compress_photo(p) for p in photos[:config.PHOTO_MAX_COUNT]]
    photo_hash = compressed[0][1]
    dup = duplicate_photo_listing(photo_hash)
    if dup and not confirm_duplicate:
        raise ServiceError("DUPLICATE_PHOTO")
    paths = _save_photos([c[0] for c in compressed])
    created = now()
    gf_until = None
    if not donate and girls_first_eligible_listing(book, tri, school["state"]):
        gf_until = iso(created + timedelta(hours=config.GIRLS_FIRST_HOURS))
    with db.connect() as conn:
        first = conn.execute("SELECT COUNT(*) FROM Listings WHERE seller_id=?",
                             (user["user_id"],)).fetchone()[0] == 0
        cur = conn.execute(
            """INSERT INTO Listings (book_id, seller_id, school_id, pickup_school_id, photo_paths,
               q_cover, q_spine, q_missing_pages, q_writing, q_water, q_readable, health_score,
               triage, predicted_price_ngn, price_reasons, asking_price_ngn, price_source,
               is_donation, status, girls_first_until, photo_hash, borderline_flag, created_at,
               expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'live',?,?,?,?,?)""",
            (book_id, user["user_id"], user.get("school_id") or pickup_school_id,
             pickup_school_id, json.dumps(paths), *[ev["points"][k] for k, _q, _o in
                                                    config.HEALTH_QUESTIONS],
             ev["score"], tri, ev["price"]["price"], json.dumps(ev["price"]["reasons"]), price,
             ev["price"]["source"], int(donate), gf_until, photo_hash,
             int(ev["classifier"]["borderline"]), iso(created),
             iso(created + timedelta(days=config.LISTING_LIFETIME_DAYS))))
        lid = cur.lastrowid
    if first:
        award_points(user["user_id"], config.POINTS_FIRST_LISTING, "first_listing", "listing", lid)
    if dup:
        queue_admin("duplicate_photo", "listing", lid,
                    f"Same photo as listing {dup['listing_id']} within 7 days. Seller confirmed "
                    "it is a different copy.")
    if ev["classifier"]["source"] == "model" and ev["classifier"]["predicted"] != tri:
        log_audit(user["user_id"], "triage_disagreement", "listing", lid,
                  f"Rule {tri}, classifier {ev['classifier']['predicted']} - rule wins (FR-14)")
    if ev["classifier"]["borderline"]:
        queue_admin("borderline_photo_review", "listing", lid,
                    f"Score {ev['score']} is borderline - check the photos.")
    if gf_until:
        _log_girls_first(lid, "window_opened", user["user_id"])
        _notify_girls_first_match(lid)
    _notify_wishlists(lid)
    return get_listing(lid)


def _log_girls_first(listing_id: int, event: str, user_id: int | None) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO GirlsFirstLog (listing_id, event, user_id, created_at) "
                      "VALUES (?,?,?,?)", (listing_id, event, user_id, now_iso()))


LISTING_SELECT = """
SELECT l.*, b.title, b.author, b.subject, b.class_level, b.exam_tag, b.edition_year,
       b.new_price_ngn, b.est_weight_kg, b.catalogue_status, b.cover_path, b.publisher,
       s.name AS pickup_school, s.lga AS pickup_lga, s.state AS pickup_state,
       s.cluster_id AS pickup_cluster, s.lat AS pickup_lat, s.lon AS pickup_lon,
       s.pickup_point_label, s.pickup_hours, s.verified AS pickup_verified,
       u.full_name AS seller_name, u.role AS seller_role, u.rating_avg AS seller_rating,
       u.rating_count AS seller_rating_count, u.status AS seller_status,
       (SELECT COUNT(*) FROM Orders o WHERE o.seller_id = l.seller_id
          AND o.status IN ('completed','payout_simulated_recorded')) AS seller_books_sold
FROM Listings l JOIN Books b ON b.book_id = l.book_id
JOIN Schools s ON s.school_id = l.pickup_school_id
JOIN Users u ON u.user_id = l.seller_id
"""


def _listing_row(r) -> dict:
    d = dict(r)
    d["photos"] = db.json_list(d.get("photo_paths"))
    d["price_reasons"] = db.json_list(d.get("price_reasons"))
    d["seller_display"] = display_name({"full_name": d["seller_name"], "role": d["seller_role"]})
    d["seller_verified"] = d["seller_status"] == "badge_verified"
    gf = parse(d.get("girls_first_until"))
    d["girls_first_active"] = bool(gf and gf > now() and d["status"] in ("live", "reserved"))
    d["saving_pct"] = rules.saving_pct(d["new_price_ngn"], d["asking_price_ngn"] or 0)
    return d


def get_listing(listing_id: int) -> dict | None:
    with db.connect() as conn:
        r = conn.execute(LISTING_SELECT + " WHERE l.listing_id=?", (listing_id,)).fetchone()
    return _listing_row(r) if r else None


def seller_listings(user_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(LISTING_SELECT + " WHERE l.seller_id=? ORDER BY l.created_at DESC",
                            (user_id,)).fetchall()
    return [_listing_row(r) for r in rows]


def set_listing_status(user: dict, listing_id: int, action: str) -> None:
    """FR-09: pause, resume, withdraw (only with no pending order), renew once (FR-10)."""
    lst = get_listing(listing_id)
    if not lst or lst["seller_id"] != user["user_id"]:
        raise ServiceError("You can only change your own listings.")
    with db.connect() as conn:
        active = conn.execute(
            f"SELECT COUNT(*) FROM Orders WHERE listing_id=? AND status IN {db.ACTIVE_ORDER_STATES}",
            (listing_id,)).fetchone()[0]
        if action == "pause" and lst["status"] == "live":
            conn.execute("UPDATE Listings SET status='paused' WHERE listing_id=?", (listing_id,))
        elif action == "resume" and lst["status"] == "paused":
            conn.execute("UPDATE Listings SET status='live' WHERE listing_id=?", (listing_id,))
        elif action == "withdraw":
            if active:
                raise ServiceError("This book has an order in progress. You can withdraw it "
                                   "once the order is resolved.")
            if lst["status"] not in ("live", "paused", "expired"):
                raise ServiceError("This listing cannot be withdrawn now.")
            conn.execute("UPDATE Listings SET status='withdrawn' WHERE listing_id=?",
                         (listing_id,))
        elif action == "renew":
            if lst["renewed"] or lst["status"] not in ("live", "expired"):
                raise ServiceError("This listing can only be renewed once.")
            conn.execute("UPDATE Listings SET status='live', renewed=1, expires_at=? "
                         "WHERE listing_id=?",
                         (iso(now() + timedelta(days=config.LISTING_LIFETIME_DAYS)), listing_id))
        else:
            raise ServiceError("That change is not possible for this listing right now.")


def edit_listing_price(user: dict, listing_id: int, new_price: int) -> None:
    lst = get_listing(listing_id)
    if not lst or lst["seller_id"] != user["user_id"]:
        raise ServiceError("You can only change your own listings.")
    if lst["status"] not in ("live", "paused"):
        raise ServiceError("You can change the price only while the book is listed.")
    if not rules.price_in_band(new_price, lst["new_price_ngn"], lst["triage"]):
        raise ServiceError(rules.price_out_of_band_message(lst["new_price_ngn"], lst["triage"]))
    with db.connect() as conn:
        conn.execute("UPDATE Listings SET asking_price_ngn=? WHERE listing_id=?",
                     (new_price, listing_id))
    if new_price < (lst["asking_price_ngn"] or 0):
        with db.connect() as conn:
            fans = conn.execute("SELECT DISTINCT user_id FROM Wishlist WHERE book_id=?",
                                (lst["book_id"],)).fetchall()
        for f in fans:
            if f[0] != user["user_id"]:
                notify(f[0], "price_drop", {"message": f"Price drop: {lst['title']} is now "
                                            f"{rules.naira(new_price)}.", "listing_id": listing_id})


# ======================================================================================
# Search and browse (FR-19, FR-20, FR-60)
# ======================================================================================

def _all_live_listings() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(LISTING_SELECT + " WHERE l.status='live'").fetchall()
    return [_listing_row(r) for r in rows]


def _matches(item: dict, f: dict) -> bool:
    q = (f.get("q") or "").strip().lower()
    if q:
        hay = f"{item['title']} {item['subject']} {item['author']}".lower()
        if not all(w in hay for w in q.split()):
            return False
    if f.get("subject") and item["subject"] != f["subject"]:
        return False
    if f.get("class_level") and item["class_level"] != f["class_level"]:
        return False
    if f.get("state") and item["pickup_state"] != f["state"]:
        return False
    if f.get("cluster") and item["pickup_cluster"] != f["cluster"]:
        return False
    if f.get("band") and item["triage"] != f["band"]:
        return False
    if f.get("max_price") and (item["asking_price_ngn"] or 0) > int(f["max_price"]):
        return False
    if f.get("exam_tag") and item["exam_tag"] != f["exam_tag"]:
        return False
    if f.get("girls_first_only") and not item["girls_first_active"]:
        return False
    if f.get("radius_km"):
        if item["distance_km"] is None or item["distance_km"] > float(f["radius_km"]):
            return False
    return True


def _match_score(item: dict, q: str) -> int:
    q = (q or "").lower().strip()
    if not q:
        return 0
    return (3 if q in item["title"].lower() else 0) + sum(
        1 for w in q.split() if w in item["title"].lower())


def search_listings(filters: dict, page: int = 1, buyer_loc: dict | None = None) -> dict:
    """FR-19/20: {total, results[20], page, pages}. All filters combinable."""
    items = location.annotate_distances(buyer_loc, _all_live_listings())
    results = [i for i in items if _matches(i, filters)]
    sort = filters.get("sort") or "Best match"
    far = float("inf")
    if sort == "Nearest first":
        results.sort(key=lambda i: (i["distance_km"] if i["distance_km"] is not None else far,
                                    -i["health_score"]))
    elif sort == "Lowest price":
        results.sort(key=lambda i: (i["asking_price_ngn"] or 0, -i["health_score"]))
    elif sort == "Highest Health Score":
        results.sort(key=lambda i: (-i["health_score"], i["asking_price_ngn"] or 0))
    else:
        results.sort(key=lambda i: (-_match_score(i, filters.get("q")), -i["health_score"],
                                    i["listing_id"]))
    total = len(results)
    pages = max(1, math.ceil(total / config.PAGE_SIZE))
    page = min(max(1, page), pages)
    start = (page - 1) * config.PAGE_SIZE
    return {"total": total, "results": results[start:start + config.PAGE_SIZE], "page": page,
            "pages": pages}


def nearest_copies(filters: dict, buyer_loc: dict | None, limit: int = 6) -> list[dict]:
    """FR-60: when a radius returns nothing, the nearest copies with real distances."""
    f = dict(filters)
    f["radius_km"] = None
    f["sort"] = "Nearest first"
    return search_listings(f, 1, buyer_loc)["results"][:limit]


def near_you(buyer_loc: dict | None, state: str | None = None, limit: int = 8) -> list[dict]:
    items = location.annotate_distances(buyer_loc, _all_live_listings())
    if buyer_loc:
        items.sort(key=lambda i: i["distance_km"] if i["distance_km"] is not None else 1e9)
    else:
        items = [i for i in items if not state or i["pickup_state"] == state] or items
        items.sort(key=lambda i: -i["health_score"])
    return items[:limit]


def girls_first_shelf(buyer_loc: dict | None, limit: int = 12) -> list[dict]:
    items = [i for i in location.annotate_distances(buyer_loc, _all_live_listings())
             if i["girls_first_active"]]
    items.sort(key=lambda i: (i["distance_km"] if i["distance_km"] is not None else 1e9))
    return items[:limit]


def other_copies(book_id: int, exclude_listing: int, buyer_loc: dict | None) -> list[dict]:
    items = [i for i in location.annotate_distances(buyer_loc, _all_live_listings())
             if i["book_id"] == book_id and i["listing_id"] != exclude_listing]
    items.sort(key=lambda i: (i["distance_km"] if i["distance_km"] is not None else 1e9))
    return items


def filter_options() -> dict:
    with db.connect() as conn:
        clusters = [r[0] for r in conn.execute("SELECT DISTINCT cluster_id FROM Schools "
                                               "ORDER BY cluster_id")]
    return {"subjects": config.SUBJECTS, "classes": config.CLASS_LEVELS,
            "states": config.STATES, "clusters": clusters}


# ======================================================================================
# Wishlist (FR-22) and Girls First notifications (FR-37)
# ======================================================================================

def add_wishlist(user_id: int, book_id: int | None = None, filters: dict | None = None,
                 state: str | None = None) -> None:
    with db.connect() as conn:
        if book_id and conn.execute("SELECT 1 FROM Wishlist WHERE user_id=? AND book_id=?",
                                    (user_id, book_id)).fetchone():
            return
        conn.execute("INSERT INTO Wishlist (user_id, book_id, filters_json, state, created_at) "
                     "VALUES (?,?,?,?,?)",
                     (user_id, book_id, json.dumps(filters or {}), state, now_iso()))


def wishlist_for(user_id: int) -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT w.*, b.title FROM Wishlist w LEFT JOIN Books b ON b.book_id=w.book_id "
            "WHERE user_id=? ORDER BY created_at DESC", (user_id,))]


def remove_wishlist(user_id: int, wish_id: int) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM Wishlist WHERE wish_id=? AND user_id=?", (wish_id, user_id))


def _notify_wishlists(listing_id: int) -> None:
    lst = get_listing(listing_id)
    if not lst:
        return
    with db.connect() as conn:
        wishes = [dict(r) for r in conn.execute("SELECT * FROM Wishlist")]
    sent = set()
    for w in wishes:
        if w["user_id"] in sent or w["user_id"] == lst["seller_id"]:
            continue
        hit = False
        if w["book_id"] and w["book_id"] == lst["book_id"]:
            hit = True
        elif not w["book_id"]:
            f = json.loads(w["filters_json"] or "{}")
            f.pop("radius_km", None)
            f.pop("sort", None)
            lst2 = dict(lst, distance_km=None)
            hit = any(v for v in f.values()) and _matches(lst2, f)
        if hit and (not w["state"] or w["state"] == lst["pickup_state"]):
            sent.add(w["user_id"])
            notify(w["user_id"], "wishlist_match",
                   {"message": f"A copy of {lst['title']} is now listed at "
                               f"{lst['pickup_school']}.", "listing_id": listing_id})


def _notify_girls_first_match(listing_id: int) -> None:
    lst = get_listing(listing_id)
    with db.connect() as conn:
        girls = conn.execute(
            "SELECT user_id FROM Users WHERE role='student' AND gender='female' AND status != "
            "'suspended' AND state=? AND user_id != ? AND (class_level=? OR user_id IN "
            "(SELECT user_id FROM Wishlist WHERE book_id=?))",
            (lst["pickup_state"], lst["seller_id"], lst["class_level"], lst["book_id"])).fetchall()
    until = parse(lst["girls_first_until"])
    for g in girls:
        notify(g[0], "girls_first_match",
               {"message": f"Girls First: {lst['title']} is listed in {lst['pickup_state']}. "
                           f"Reserve it before {until:%d %b %Y, %H:%M}.",
                "listing_id": listing_id})


# ======================================================================================
# Orders (FR-23 to FR-26, FR-15, FR-24 state machine)
# ======================================================================================

TRANSITIONS = {
    "start_payment": ({"reserved_unpaid"}, "payment_pending"),
    "payment_failed": ({"payment_pending"}, "reserved_unpaid"),
    "confirm_paid": ({"payment_pending"}, "paid_simulated"),
    "drop": ({"paid_simulated"}, "dropped_at_school"),
    "collect": ({"dropped_at_school"}, "collected"),
    "complete": ({"collected"}, "completed"),
    "payout_recorded": ({"completed"}, "payout_simulated_recorded"),
    "cancel": ({"reserved_unpaid", "payment_pending"}, "cancelled"),
    "expire_unpaid": ({"reserved_unpaid", "payment_pending"}, "expired"),
    "refund_start": ({"paid_simulated", "dropped_at_school", "disputed", "collected"},
                     "refund_pending"),
    "refunded": ({"refund_pending"}, "refunded"),
    "expire_after_refund": ({"refund_pending"}, "expired"),
    "dispute": ({"collected", "completed", "payout_simulated_recorded", "dropped_at_school"},
                "disputed"),
}

STATUS_TEXT = {
    "reserved_unpaid": "Reserved - waiting for simulated payment",
    "payment_pending": "Simulated payment in progress",
    "paid_simulated": "Paid (simulated)",
    "dropped_at_school": "Dropped at school",
    "collected": "Collected",
    "completed": "Completed",
    "payout_simulated_recorded": "Completed - simulated payout recorded",
    "payment_failed": "Simulated payment failed",
    "cancelled": "Cancelled", "expired": "Expired", "disputed": "Disputed",
    "refund_pending": "Simulated refund pending", "refunded": "Refunded (simulated)",
}
TIMELINE = ["reserved_unpaid", "paid_simulated", "dropped_at_school", "collected", "completed",
            "payout_simulated_recorded"]


def transition(conn, order_id: int, action: str, actor_id: int | None, note: str = "",
               notify_parties: bool = True) -> str:
    """The only place order status changes. Invalid transitions raise a handled error."""
    row = conn.execute("SELECT status, buyer_id, seller_id FROM Orders WHERE order_id=?",
                       (order_id,)).fetchone()
    if not row:
        raise ServiceError("We could not find that order.")
    allowed, new = TRANSITIONS[action]
    if row["status"] not in allowed:
        raise ServiceError(f"This order is '{STATUS_TEXT.get(row['status'], row['status'])}', "
                           "so that step is not possible.")
    ts = now_iso()
    stamp = {"paid_simulated": "paid_at", "dropped_at_school": "dropped_at",
             "collected": "collected_at", "completed": "completed_at"}.get(new)
    if stamp:
        conn.execute(f"UPDATE Orders SET status=?, {stamp}=? WHERE order_id=?", (new, ts, order_id))
    else:
        conn.execute("UPDATE Orders SET status=? WHERE order_id=?", (new, order_id))
    conn.execute("INSERT INTO OrderHistory (order_id, from_status, to_status, actor_id, note, "
                 "created_at) VALUES (?,?,?,?,?,?)",
                 (order_id, row["status"], new, actor_id, note, ts))
    if notify_parties:
        msg = f"Order #{order_id}: {STATUS_TEXT.get(new, new)}."
        for uid in (row["buyer_id"], row["seller_id"]):
            _notify_conn(conn, uid, "order_" + new, {"message": msg, "order_id": order_id})
    return new


def commission_pct() -> float:
    with db.connect() as conn:
        r = conn.execute("SELECT value FROM Settings WHERE key='commission_pct'").fetchone()
    return float(r[0]) if r else config.COMMISSION_PCT


def can_reserve(user: dict | None, lst: dict) -> tuple[bool, str | None]:
    if not user:
        return False, "sign_in"
    if not is_access_active(user):
        return False, "Your account is suspended, so you cannot buy books right now."
    if lst["seller_id"] == user["user_id"]:
        return False, "You cannot buy your own book."
    if lst["status"] != "live":
        return False, "This copy was just reserved."
    if lst["girls_first_active"] and user.get("gender") != "female":
        until = parse(lst["girls_first_until"])
        return False, (f"Girls First until {until:%d %b %Y, %H:%M} - you can buy it after then "
                       "if it is still available.")
    return True, None


def max_vouchers(user: dict, price: int) -> int:
    by_points = (user.get("loop_points_balance") or 0) // config.POINTS_VOUCHER_COST
    by_price = int(price * config.VOUCHER_MAX_PCT_OF_PRICE) // config.VOUCHER_VALUE_NGN
    # Vouchers come out of BookLoop's own commission: rewards never outspend the fee.
    by_fee = int(price * commission_pct() / 100) // config.VOUCHER_VALUE_NGN
    return max(0, min(by_points, by_price, by_fee))


def _pickup_code(conn, school_id: int) -> str:
    today = now().strftime("%Y-%m-%d")
    used = {r[0] for r in conn.execute(
        "SELECT pickup_code FROM Orders WHERE pickup_school_id=? AND substr(created_at,1,10)=?",
        (school_id, today))}
    while True:
        code = f"{secrets.randbelow(10000):04d}"
        if code not in used:
            return code


def create_order(buyer: dict, listing_id: int, buyer_loc: dict | None = None,
                 vouchers: int = 0) -> dict:
    """FR-23: creates an Order in reserved_unpaid; listing becomes reserved."""
    lst = get_listing(listing_id)
    if not lst:
        raise ServiceError("We could not find that book.")
    ok, reason = can_reserve(buyer, lst)
    if not ok:
        raise ServiceError(reason)
    split = rules.split_price(lst["asking_price_ngn"], commission_pct(), school_fee_pct())
    vouchers = max(0, min(int(vouchers), max_vouchers(buyer, lst["asking_price_ngn"])))
    voucher_ngn = vouchers * config.VOUCHER_VALUE_NGN
    km = location.distance_km((buyer_loc["lat"], buyer_loc["lon"]) if buyer_loc else None,
                              (lst["pickup_lat"], lst["pickup_lon"]))
    created = now()
    in_window = lst["girls_first_active"] and buyer.get("gender") == "female"
    with db.connect() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            fresh = conn.execute("SELECT status FROM Listings WHERE listing_id=?",
                                 (listing_id,)).fetchone()
            if fresh["status"] != "live":
                raise ServiceError("This copy was just reserved.")
            cur = conn.execute(
                """INSERT INTO Orders (listing_id, buyer_id, seller_id, price_ngn, commission_ngn,
                   school_fee_ngn, seller_credit_ngn, voucher_ngn, buyer_pays_ngn, sponsor_funded,
                   pickup_school_id, pickup_code, status, distance_km, buyer_location_source,
                   girls_first_reservation, created_at, reserved_until)
                   VALUES (?,?,?,?,?,?,?,?,?,0,?,?,'reserved_unpaid',?,?,?,?,?)""",
                (listing_id, buyer["user_id"], lst["seller_id"], split["price_ngn"],
                 split["commission_ngn"], split["school_fee_ngn"], split["seller_credit_ngn"],
                 voucher_ngn, split["price_ngn"] - voucher_ngn, lst["pickup_school_id"],
                 _pickup_code(conn, lst["pickup_school_id"]),
                 round(km, 2) if km is not None else None,
                 (buyer_loc or {}).get("source", "none"), int(bool(in_window)), iso(created),
                 iso(created + timedelta(minutes=config.PAYMENT_WINDOW_MINUTES))))
            oid = cur.lastrowid
            conn.execute("UPDATE Listings SET status='reserved' WHERE listing_id=?", (listing_id,))
            conn.execute("INSERT INTO OrderHistory (order_id, from_status, to_status, actor_id, "
                         "note, created_at) VALUES (?,?,?,?,?,?)",
                         (oid, None, "reserved_unpaid", buyer["user_id"], "Order created",
                          iso(created)))
            for uid in (buyer["user_id"], lst["seller_id"]):
                _notify_conn(conn, uid, "order_reserved",
                             {"message": f"Order #{oid}: {lst['title']} is reserved.",
                              "order_id": oid})
            conn.commit()
        except ServiceError:
            conn.rollback()
            raise
        except db.sqlite3.IntegrityError as exc:
            conn.rollback()
            raise ServiceError("This copy was just reserved.") from exc
    if in_window:
        _log_girls_first(listing_id, "reserved_in_window", buyer["user_id"])
    return order_response(oid)


def get_order(order_id: int) -> dict | None:
    with db.connect() as conn:
        r = conn.execute(
            """SELECT o.*, b.title, b.new_price_ngn, b.book_id, b.subject, b.class_level,
               b.cover_path, l.photo_paths, l.health_score,
               s.name AS pickup_school, s.lga AS pickup_lga, s.state AS pickup_state,
               s.pickup_point_label, s.pickup_hours, s.lat AS pickup_lat, s.lon AS pickup_lon,
               ub.full_name AS buyer_name, ub.role AS buyer_role,
               us.full_name AS seller_name, us.role AS seller_role
               FROM Orders o JOIN Listings l ON l.listing_id=o.listing_id
               JOIN Books b ON b.book_id=l.book_id JOIN Schools s ON s.school_id=o.pickup_school_id
               JOIN Users ub ON ub.user_id=o.buyer_id JOIN Users us ON us.user_id=o.seller_id
               WHERE o.order_id=?""", (order_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["history"] = [dict(h) for h in conn.execute(
            "SELECT * FROM OrderHistory WHERE order_id=? ORDER BY entry_id", (order_id,))]
        p = conn.execute("SELECT * FROM Payments WHERE order_id=? ORDER BY payment_id DESC "
                         "LIMIT 1", (order_id,)).fetchone()
        d["payment"] = dict(p) if p else None
        po = conn.execute("SELECT * FROM Payouts WHERE order_id=?", (order_id,)).fetchone()
        d["payout"] = dict(po) if po else None
        disp = conn.execute("SELECT * FROM Disputes WHERE order_id=? ORDER BY dispute_id DESC "
                            "LIMIT 1", (order_id,)).fetchone()
        d["dispute"] = dict(disp) if disp else None
    d["photos"] = db.json_list(d.get("photo_paths"))
    d["buyer_display"] = display_name({"full_name": d["buyer_name"], "role": d["buyer_role"]})
    d["seller_display"] = display_name({"full_name": d["seller_name"], "role": d["seller_role"]})
    d["distance_text"] = location.distance_text(d["distance_km"])
    d["range_label"] = location.range_label(d["distance_km"])
    return d


def order_response(order_id: int) -> dict:
    """Appendix D.1 shape."""
    o = get_order(order_id)
    pay = o["payment"]
    return {
        "order_id": o["order_id"], "listing_id": o["listing_id"], "buyer": o["buyer_display"],
        "price_ngn": o["price_ngn"], "commission_ngn": o["commission_ngn"],
        "seller_credit_ngn": o["seller_credit_ngn"], "school_fee_ngn": o["school_fee_ngn"],
        "voucher_ngn": o["voucher_ngn"], "buyer_pays_ngn": o["buyer_pays_ngn"],
        "pickup_school": f"{o['pickup_school']} ({o['pickup_point_label']})",
        "pickup_code": o["pickup_code"], "status": o["status"],
        "reserved_until": o["reserved_until"],
        "distance_km": round(o["distance_km"], 1) if o["distance_km"] is not None else None,
        "distance_label": o["range_label"],
        "payment": ({"provider": pay["provider"], "reference": pay["reference"],
                     "amount_kobo": pay["amount_kobo"], "status": pay["status"],
                     "note": config.SIM_LABEL} if pay else None),
    }


def orders_for(user_id: int, side: str) -> list[dict]:
    col = "buyer_id" if side == "buyer" else "seller_id"
    with db.connect() as conn:
        ids = [r[0] for r in conn.execute(
            f"SELECT order_id FROM Orders WHERE {col}=? ORDER BY created_at DESC", (user_id,))]
    return [get_order(i) for i in ids]


def next_action_text(o: dict, viewer_id: int) -> str:
    st_ = o["status"]
    school = o["pickup_school"]
    buyer = viewer_id == o["buyer_id"]
    if st_ in ("reserved_unpaid", "payment_pending"):
        return ("Complete the simulated checkout to keep this book."
                if buyer else "Waiting for the buyer's simulated payment.")
    if st_ == "paid_simulated":
        friday = _next_weekday(now().date(), config.PICKUP_WEEKDAY)
        return (f"Meet the seller at {school} ({o['pickup_point_label']}, "
                f"{o['pickup_hours']}) and show code {o['pickup_code']}, or wait for the "
                "seller to leave it at the desk." if buyer
                else f"Meet the buyer at {school} and type in their 4-digit code below, or "
                     f"leave the book at the desk by {friday:%A %d %b}.")
    if st_ == "dropped_at_school":
        return (f"Collect your book at {school} ({o['pickup_point_label']}). Show pickup code "
                f"{o['pickup_code']}." if buyer else "The buyer will collect it with their code.")
    if st_ in ("collected", "completed", "payout_simulated_recorded"):
        if buyer and o.get("handover_mode") == "self_service":
            return ("Done. Check the book - if it is not as described, use Report a problem "
                    "within 7 days.")
        return "All done. Thank you for keeping a book in use."
    if st_ == "disputed":
        return "The pickup point's host is reviewing this order."
    if st_ in ("refund_pending", "refunded"):
        return "This order was refunded in full through the simulated refund."
    return "No action needed."


def school_admin_drop(order_id: int, actor: dict, condition: str) -> dict:
    """FR-15: School Admin confirms drop-off and condition (Match / Worse / Much worse)."""
    o = get_order(order_id)
    _require_school_authority(actor, o["pickup_school_id"])
    if condition not in ("Match", "Worse than described", "Much worse"):
        raise ServiceError("Choose how the condition compares with the listing.")
    with db.connect() as conn:
        transition(conn, order_id, "drop", actor["user_id"], f"Condition: {condition}")
        conn.execute("UPDATE Orders SET condition_result=? WHERE order_id=?",
                     (condition, order_id))
    if condition == "Much worse":
        _much_worse(order_id, actor)
    return get_order(order_id)


def _much_worse(order_id: int, actor: dict) -> None:
    """FR-15: re-triage, cancel the sale at no fault to the buyer, lower seller rating."""
    from app import payments
    o = get_order(order_id)
    payments.refund_payment(order_id, None, "Condition much worse than described (FR-15)",
                            actor)
    with db.connect() as conn:
        conn.execute("UPDATE Listings SET status='withdrawn', triage=? WHERE listing_id=?",
                     (config.TRIAGE_REPAIR, o["listing_id"]))
        conn.execute("INSERT INTO Ratings (order_id, rater_id, ratee_id, stars, tag, created_at)"
                     " VALUES (?,?,?,?,?,?)",
                     (order_id, actor["user_id"], o["seller_id"], 1, "Much worse than described",
                      now_iso()))
        cutoff = iso(now() - timedelta(days=config.MUCH_WORSE_SUSPEND_DAYS))
        n = conn.execute("SELECT COUNT(*) FROM Ratings WHERE ratee_id=? AND tag='Much worse "
                         "than described' AND created_at>=?", (o["seller_id"], cutoff)).fetchone()[0]
        if n >= config.MUCH_WORSE_SUSPEND_COUNT:
            conn.execute("UPDATE Users SET listing_rights_suspended=1 WHERE user_id=?",
                         (o["seller_id"],))
    _refresh_rating(o["seller_id"])
    if n >= config.MUCH_WORSE_SUSPEND_COUNT:
        queue_admin("listing_rights_review", "user", o["seller_id"],
                    "Two 'much worse than described' handovers in 90 days.")
        log_audit(actor["user_id"], "suspend_listing_rights", "user", o["seller_id"],
                  "FR-43 automatic pause pending admin review")


def complete_with_code(order_id: int, code: str, actor: dict) -> dict:
    """FR-25: School Admin enters the buyer's 4-digit code. Wrong code cannot complete."""
    from app import payments
    o = get_order(order_id)
    _require_school_authority(actor, o["pickup_school_id"])
    if o["status"] != "dropped_at_school":
        raise ServiceError("This book has not been dropped at the school yet.")
    if not _code_ok(o, code):
        raise ServiceError("That pickup code does not match. Ask the buyer to show the code in "
                           "My Books.")
    with db.connect() as conn:
        transition(conn, order_id, "collect", actor["user_id"], "Pickup code matched")
        transition(conn, order_id, "complete", actor["user_id"], "Handover complete")
        conn.execute("UPDATE Listings SET status='sold' WHERE listing_id=?", (o["listing_id"],))
        conn.execute("UPDATE Orders SET handover_mode=COALESCE(handover_mode,'desk') WHERE "
                     "order_id=?", (order_id,))
    return _completion_effects(order_id)


def _code_ok(order: dict, code: str) -> bool:
    """Five tries per order, counted before the check, so a code cannot be guessed."""
    with db.connect() as conn:
        cur = conn.execute("UPDATE Orders SET code_attempts=COALESCE(code_attempts,0)+1 WHERE "
                           "order_id=? AND COALESCE(code_attempts,0) < ?",
                           (order["order_id"], config.CODE_MAX_ATTEMPTS))
        allowed = cur.rowcount == 1
    if not allowed:
        raise ServiceError("Too many wrong codes. This handover is locked for safety. Ask "
                           "BookLoop support to help.")
    ok = hmac.compare_digest((code or "").strip().encode(), order["pickup_code"].encode())
    if not ok and (order.get("code_attempts") or 0) + 1 >= config.CODE_MAX_ATTEMPTS:
        queue_admin("pickup_code_locked", "order", order["order_id"],
                    "Five wrong pickup codes. Check with the buyer, then refund or resolve.")
    return ok


def seller_confirm_handover(order_id: int, seller: dict, code: str) -> dict:
    """Self-service handover: buyer and seller meet at the pickup point, the buyer shows
    their 4-digit code and the seller types it in. No staff needed; staff handle only
    exceptions (the buyer can still report a problem within 7 days)."""
    o = get_order(order_id)
    if not o or o["seller_id"] != seller["user_id"]:
        raise ServiceError(config.ACCESS_DENIED)
    if o["status"] not in ("paid_simulated", "dropped_at_school"):
        raise ServiceError("This order is not waiting for a handover.")
    if not _code_ok(o, code):
        raise ServiceError("That code does not match. Ask the buyer to open My books and show "
                           "you their pickup code.")
    with db.connect() as conn:
        if o["status"] == "paid_simulated":
            transition(conn, order_id, "drop", seller["user_id"],
                       "Self-service: seller at the pickup point", notify_parties=False)
        transition(conn, order_id, "collect", seller["user_id"],
                   "Self-service: buyer's code matched")
        transition(conn, order_id, "complete", seller["user_id"], "Handover complete")
        conn.execute("UPDATE Orders SET handover_mode='self_service', condition_result="
                     "COALESCE(condition_result, 'Checked by buyer') WHERE order_id=?",
                     (order_id,))
        conn.execute("UPDATE Listings SET status='sold' WHERE listing_id=?", (o["listing_id"],))
    return _completion_effects(order_id)


def _completion_effects(order_id: int) -> dict:
    """FR-26: simulated payout, points, rating prompts. Runs once per order."""
    from app import payments
    o = get_order(order_id)
    payments.pay_seller(order_id)
    award_points(o["seller_id"], config.POINTS_SALE, "sale_complete", "order", order_id)
    award_points(o["buyer_id"], config.POINTS_BUY, "buy_complete", "order", order_id)
    with db.connect() as conn:
        listing = conn.execute("SELECT is_donation FROM Listings WHERE listing_id=?",
                               (o["listing_id"],)).fetchone()
    if listing and listing["is_donation"]:
        award_points(o["seller_id"], config.POINTS_DONATE, "donate", "order", order_id)
    for uid, other in ((o["buyer_id"], "seller"), (o["seller_id"], "buyer")):
        notify(uid, "rate_prompt", {"message": f"Order #{order_id} is complete. Please rate the "
                                               f"{other}.", "order_id": order_id})
    return get_order(order_id)


def _require_school_authority(actor: dict, school_id: int,
                              allow_helpers: bool = True) -> None:
    """Hosts (the point's School Admin) and platform admins always; helpers for day-to-day
    desk work (drop-offs, codes, disputes), but not for student badges."""
    if is_point_host(actor, school_id):
        return
    if allow_helpers and is_point_helper(actor, school_id):
        return
    raise ServiceError(config.ACCESS_DENIED)


def cancel_order(order_id: int, actor: dict) -> None:
    o = get_order(order_id)
    if actor["user_id"] != o["buyer_id"] and actor.get("role") != "platform_admin":
        raise ServiceError(config.ACCESS_DENIED)
    with db.connect() as conn:
        conn.execute("UPDATE Payments SET status='simulated_failed', raw_status='cancelled', "
                     "updated_at=? WHERE order_id=? AND status='simulated_pending'",
                     (now_iso(), order_id))
        transition(conn, order_id, "cancel", actor["user_id"], "Cancelled before payment")
        conn.execute("UPDATE Listings SET status='live' WHERE listing_id=? AND status='reserved'",
                     (o["listing_id"],))


def rate_order(order_id: int, rater: dict, stars: int, tag: str | None) -> None:
    """FR-43: 1-5 stars plus one optional tag after completion."""
    o = get_order(order_id)
    if o["status"] not in ("completed", "payout_simulated_recorded"):
        raise ServiceError("You can rate once the handover is complete.")
    if rater["user_id"] not in (o["buyer_id"], o["seller_id"]):
        raise ServiceError(config.ACCESS_DENIED)
    ratee = o["seller_id"] if rater["user_id"] == o["buyer_id"] else o["buyer_id"]
    col = "rated_by_buyer" if rater["user_id"] == o["buyer_id"] else "rated_by_seller"
    with db.connect() as conn:
        try:
            conn.execute("INSERT INTO Ratings (order_id, rater_id, ratee_id, stars, tag, "
                         "created_at) VALUES (?,?,?,?,?,?)",
                         (order_id, rater["user_id"], ratee, int(stars), tag, now_iso()))
        except db.sqlite3.IntegrityError as exc:
            raise ServiceError("You have already rated this order.") from exc
        conn.execute(f"UPDATE Orders SET {col}=1 WHERE order_id=?", (order_id,))
    _refresh_rating(ratee)


def _refresh_rating(user_id: int) -> None:
    with db.connect() as conn:
        rows = conn.execute("SELECT stars FROM Ratings WHERE ratee_id=? ORDER BY created_at DESC"
                            " LIMIT ?", (user_id, config.RATING_WINDOW)).fetchall()
        count = conn.execute("SELECT COUNT(*) FROM Ratings WHERE ratee_id=?",
                             (user_id,)).fetchone()[0]
        avg = round(sum(r[0] for r in rows) / len(rows), 1) if rows else 0
        conn.execute("UPDATE Users SET rating_avg=?, rating_count=? WHERE user_id=?",
                     (avg, count, user_id))


# ---- Disputes (FR-47) --------------------------------------------------------------

def open_dispute(order_id: int, user: dict, reason: str) -> None:
    o = get_order(order_id)
    if user["user_id"] not in (o["buyer_id"], o["seller_id"]):
        raise ServiceError(config.ACCESS_DENIED)
    if reason not in ("Condition", "Wrong book", "No-show", "Other"):
        raise ServiceError("Choose a reason for the dispute.")
    ref = parse(o["collected_at"] or o["dropped_at"] or o["created_at"])
    if ref and now() - ref > timedelta(days=config.DISPUTE_WINDOW_DAYS):
        raise ServiceError("Disputes can be opened up to 7 days after collection.")
    with db.connect() as conn:
        transition(conn, order_id, "dispute", user["user_id"], f"Dispute: {reason}")
        conn.execute("INSERT INTO Disputes (order_id, opened_by, reason, prior_status, "
                     "created_at) VALUES (?,?,?,?,?)",
                     (order_id, user["user_id"], reason, o["status"], now_iso()))
    queue_admin("dispute", "order", order_id, f"Dispute opened: {reason}")


def resolve_dispute(order_id: int, actor: dict, resolution: str, note: str) -> None:
    from app import payments
    o = get_order(order_id)
    _require_school_authority(actor, o["pickup_school_id"])
    if not (note or "").strip():
        raise ServiceError("Add a short note explaining the decision.")
    d = o["dispute"]
    if not d or d["status"] != "open":
        raise ServiceError("There is no open dispute on this order.")
    if resolution == "Complete anyway":
        prior = d["prior_status"]
        with db.connect() as conn:
            conn.execute("UPDATE Orders SET status=? WHERE order_id=?", (prior, order_id))
            conn.execute("INSERT INTO OrderHistory (order_id, from_status, to_status, actor_id, "
                         "note, created_at) VALUES (?,?,?,?,?,?)",
                         (order_id, "disputed", prior, actor["user_id"],
                          f"Dispute resolved: {note}", now_iso()))
        if prior == "dropped_at_school":
            pass  # buyer still collects with the code
    elif resolution in ("Refund the buyer", "Re-triage to Recycle"):
        payments.refund_payment(order_id, None, f"Dispute: {note}", actor)
        if resolution == "Re-triage to Recycle":
            with db.connect() as conn:
                conn.execute("UPDATE Listings SET status='withdrawn', triage='Recycle' "
                             "WHERE listing_id=?", (o["listing_id"],))
            add_recycle_item(get_user(o["seller_id"]), o["pickup_school_id"],
                             book_id=o["book_id"], listing_id=o["listing_id"])
    else:
        raise ServiceError("Choose a resolution.")
    with db.connect() as conn:
        conn.execute("UPDATE Disputes SET status='resolved', resolution=?, resolution_note=?, "
                     "resolved_by=?, resolved_at=? WHERE dispute_id=?",
                     (resolution, note, actor["user_id"], now_iso(), d["dispute_id"]))
    log_audit(actor["user_id"], "dispute_resolved", "order", order_id, f"{resolution}: {note}")


# ======================================================================================
# Recycle routing (FR-27 to FR-32)
# ======================================================================================

def cluster_coords(cluster_id: str) -> tuple[float, float] | None:
    with db.connect() as conn:
        rows = conn.execute("SELECT lat, lon FROM Schools WHERE cluster_id=? AND lat IS NOT NULL",
                            (cluster_id,)).fetchall()
    if not rows:
        return None
    return (sum(r[0] for r in rows) / len(rows), sum(r[1] for r in rows) / len(rows))


def nearest_recyclers(cluster_id: str) -> list[dict]:
    """FR-28: verified, not suspended, sorted by Haversine distance to the cluster."""
    point = cluster_coords(cluster_id)
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM Recyclers WHERE verified=1 AND suspended=0")]
    for r in rows:
        r["distance_km"] = location.distance_km(point, (r["lat"], r["lon"]))
    rows.sort(key=lambda r: r["distance_km"] if r["distance_km"] is not None else 1e9)
    return rows


def _pool(conn, cluster_id: str, school_id: int) -> dict:
    row = conn.execute("SELECT * FROM RecyclePickups WHERE cluster_id=? AND status='pooled' "
                       "ORDER BY pickup_id DESC LIMIT 1", (cluster_id,)).fetchone()
    if row:
        return dict(row)
    cur = conn.execute("INSERT INTO RecyclePickups (cluster_id, school_id, status, est_kg, "
                       "created_at) VALUES (?,?,'pooled',0,?)", (cluster_id, school_id, now_iso()))
    return dict(conn.execute("SELECT * FROM RecyclePickups WHERE pickup_id=?",
                             (cur.lastrowid,)).fetchone())


def pool_status(cluster_id: str) -> dict:
    with db.connect() as conn:
        pool = conn.execute("SELECT * FROM RecyclePickups WHERE cluster_id=? AND status='pooled' "
                            "ORDER BY pickup_id DESC LIMIT 1", (cluster_id,)).fetchone()
        n, kg, oldest = 0, 0.0, None
        if pool:
            r = conn.execute("SELECT COUNT(*), COALESCE(SUM(est_kg),0), MIN(created_at) FROM "
                             "RecycleItems WHERE pickup_id=?", (pool["pickup_id"],)).fetchone()
            n, kg, oldest = r[0], r[1], r[2]
        sched = conn.execute("SELECT * FROM RecyclePickups WHERE cluster_id=? AND status IN "
                             "('scheduled','collected') ORDER BY pickup_id DESC",
                             (cluster_id,)).fetchall()
    return {"cluster_id": cluster_id, "items": n, "kg": round(kg, 2), "oldest": oldest,
            "threshold_kg": config.POOL_THRESHOLD_KG,
            "pickup_id": pool["pickup_id"] if pool else None,
            "scheduled": [dict(s) for s in sched]}


def route_recycle(items: int, school: dict, recycler_id: int | None = None) -> dict:
    """FR-28/29, Appendix D.2 shape."""
    options = nearest_recyclers(school["cluster_id"])
    if not options:
        raise ServiceError("No verified recycler serves this cluster yet. Your book stays in the "
                           "school pool until one is added.")
    rec = next((r for r in options if r["recycler_id"] == recycler_id), options[0])
    est_kg = round(items * config.BOOK_EST_WEIGHT_KG, 2)
    pool = pool_status(school["cluster_id"])
    return {"cluster_id": school["cluster_id"], "recycler": rec["business_name"],
            "recycler_id": rec["recycler_id"], "verified": bool(rec["verified"]),
            "rate_per_kg_ngn": rec["rate_per_kg_ngn"],
            "distance_km": rec["distance_km"], "items": items, "est_kg": est_kg,
            "quote_ngn": int(rules.round_half_up(est_kg * rec["rate_per_kg_ngn"])),
            "pool_total_kg_after": round(pool["kg"] + est_kg, 2),
            "pool_threshold_kg": config.POOL_THRESHOLD_KG,
            "alternatives": options[:2],
            "note": "Estimate - final amount uses weighed kg at pickup."}


def add_recycle_item(user: dict, school_id: int, book_id: int | None = None,
                     listing_id: int | None = None, recycler_id: int | None = None,
                     choice_reason: str | None = None, answers: dict | None = None) -> dict:
    """FR-27: one RecycleItem per book at 0.45 kg; it waits in the school cluster pool."""
    if not is_access_active(user):
        raise ServiceError("Your account is suspended, so you cannot add books right now.")
    school = get_school(school_id)
    if not school:
        raise ServiceError("Choose the school where you will drop the book.")
    if listing_id is None and book_id and answers:
        points = rules.answer_points(answers)
        with db.connect() as conn:
            cur = conn.execute(
                """INSERT INTO Listings (book_id, seller_id, school_id, pickup_school_id,
                   photo_paths, q_cover, q_spine, q_missing_pages, q_writing, q_water, q_readable,
                   health_score, triage, status, created_at) VALUES
                   (?,?,?,?,'[]',?,?,?,?,?,?,?,?, 'recycle_routed', ?)""",
                (book_id, user["user_id"], user.get("school_id") or school_id, school_id,
                 *[points[k] for k, _q, _o in config.HEALTH_QUESTIONS], sum(points.values()),
                 rules.triage(sum(points.values())), now_iso()))
            listing_id = cur.lastrowid
    elif listing_id:
        with db.connect() as conn:
            conn.execute("UPDATE Listings SET status='recycle_routed' WHERE listing_id=? AND "
                         "status IN ('live','paused','draft','expired','withdrawn')",
                         (listing_id,))
    options = nearest_recyclers(school["cluster_id"])
    with db.connect() as conn:
        pool = _pool(conn, school["cluster_id"], school_id)
        chosen = recycler_id or (options[0]["recycler_id"] if options else None)
        if chosen and pool.get("recycler_id") is None:
            conn.execute("UPDATE RecyclePickups SET recycler_id=? WHERE pickup_id=?",
                         (chosen, pool["pickup_id"]))
        cur = conn.execute(
            "INSERT INTO RecycleItems (pickup_id, listing_id, book_id, contributor_id, est_kg, "
            "recycler_choice_reason, created_at) VALUES (?,?,?,?,?,?,?)",
            (pool["pickup_id"], listing_id, book_id, user["user_id"], config.BOOK_EST_WEIGHT_KG,
             choice_reason, now_iso()))
        item_id = cur.lastrowid
        conn.execute("UPDATE RecyclePickups SET est_kg=(SELECT COALESCE(SUM(est_kg),0) FROM "
                     "RecycleItems WHERE pickup_id=?) WHERE pickup_id=?",
                     (pool["pickup_id"], pool["pickup_id"]))
    if recycler_id and options and recycler_id != options[0]["recycler_id"]:
        log_audit(user["user_id"], "recycler_second_choice", "recycle_item", item_id,
                  choice_reason or "Chose the second-nearest recycler")
    check_pools()
    return {"item_id": item_id, "pool": pool_status(school["cluster_id"])}


def _next_weekday(d: date, weekday: int) -> date:
    days = (weekday - d.weekday()) % 7
    return d + timedelta(days=days or 7)


def check_pools() -> list[int]:
    """FR-30: 20 kg OR 14 days since the oldest item -> propose next Friday 2-4 pm."""
    scheduled = []
    with db.connect() as conn:
        pools = conn.execute("SELECT * FROM RecyclePickups WHERE status='pooled'").fetchall()
        for p in pools:
            r = conn.execute("SELECT COUNT(*), COALESCE(SUM(est_kg),0), MIN(created_at) FROM "
                             "RecycleItems WHERE pickup_id=?", (p["pickup_id"],)).fetchone()
            if not r[0]:
                continue
            age = now() - parse(r[2])
            if r[1] + 1e-9 >= config.POOL_THRESHOLD_KG or age >= timedelta(
                    days=config.POOL_MAX_AGE_DAYS):
                options = nearest_recyclers(p["cluster_id"])
                rec_id = p["recycler_id"]
                if not any(o["recycler_id"] == rec_id for o in options):
                    rec_id = options[0]["recycler_id"] if options else None
                if rec_id is None:
                    continue
                rate = next(o["rate_per_kg_ngn"] for o in options if o["recycler_id"] == rec_id)
                day = _next_weekday(now().date(), config.PICKUP_WEEKDAY)
                conn.execute(
                    "UPDATE RecyclePickups SET status='scheduled', scheduled_date=?, recycler_id=?,"
                    " est_kg=?, quote_ngn=? WHERE pickup_id=?",
                    (f"{day.isoformat()}T14:00:00", rec_id, round(r[1], 2),
                     int(rules.round_half_up(r[1] * rate)), p["pickup_id"]))
                scheduled.append(p["pickup_id"])
                why = "the pool reached 20 kg" if r[1] >= config.POOL_THRESHOLD_KG else \
                    "the oldest book has waited 14 days"
                msg = (f"Recycle pickup proposed for {p['cluster_id']} on {day:%A %d %b %Y}, "
                       f"{config.PICKUP_WINDOW}, because {why}.")
                admins = conn.execute("SELECT admin_user_id FROM Schools WHERE cluster_id=? AND "
                                      "admin_user_id IS NOT NULL", (p["cluster_id"],)).fetchall()
                rec_user = conn.execute("SELECT user_id FROM Recyclers WHERE recycler_id=?",
                                        (rec_id,)).fetchone()
                targets = {a[0] for a in admins} | ({rec_user[0]} if rec_user and rec_user[0]
                                                    else set())
                contributors = {c[0] for c in conn.execute(
                    "SELECT DISTINCT contributor_id FROM RecycleItems WHERE pickup_id=?",
                    (p["pickup_id"],))}
                for uid in targets | contributors:
                    _notify_conn(conn, uid, "recycle_scheduled",
                                 {"message": msg, "pickup_id": p["pickup_id"]})
    return scheduled


def get_pickup(pickup_id: int) -> dict | None:
    with db.connect() as conn:
        r = conn.execute(
            "SELECT p.*, r.business_name, r.rate_per_kg_ngn, r.user_id AS recycler_user_id "
            "FROM RecyclePickups p LEFT JOIN Recyclers r ON r.recycler_id=p.recycler_id "
            "WHERE p.pickup_id=?", (pickup_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["item_count"] = conn.execute("SELECT COUNT(*) FROM RecycleItems WHERE pickup_id=?",
                                       (pickup_id,)).fetchone()[0]
    return d


def _require_pickup_authority(actor: dict, pickup: dict) -> None:
    if actor.get("role") == "platform_admin":
        return
    if actor.get("role") == "recycler" and actor["user_id"] == pickup.get("recycler_user_id"):
        return
    if actor.get("role") == "school_admin":
        school = get_school(actor.get("school_id"))
        if school and school["cluster_id"] == pickup["cluster_id"]:
            return
    raise ServiceError(config.ACCESS_DENIED)


def propose_alternative_date(pickup_id: int, actor: dict, new_date: date) -> None:
    p = get_pickup(pickup_id)
    _require_pickup_authority(actor, p)
    if p["status"] != "scheduled":
        raise ServiceError("Only a scheduled pickup can be moved.")
    if p["alt_date_proposed"]:
        raise ServiceError("One alternative date has already been proposed for this pickup.")
    with db.connect() as conn:
        conn.execute("UPDATE RecyclePickups SET scheduled_date=?, alt_date_proposed=1 WHERE "
                     "pickup_id=?", (f"{new_date.isoformat()}T14:00:00", pickup_id))
    log_audit(actor["user_id"], "pickup_date_moved", "recycle_pickup", pickup_id,
              f"New date {new_date.isoformat()}")


def confirm_pickup_date(pickup_id: int, actor: dict) -> None:
    p = get_pickup(pickup_id)
    _require_pickup_authority(actor, p)
    with db.connect() as conn:
        conn.execute("UPDATE RecyclePickups SET confirmed_by=? WHERE pickup_id=?",
                     (actor["role"], pickup_id))


def recycler_collect(pickup_id: int, actor: dict) -> None:
    p = get_pickup(pickup_id)
    _require_pickup_authority(actor, p)
    if p["status"] != "scheduled":
        raise ServiceError("This pickup is not scheduled.")
    with db.connect() as conn:
        conn.execute("UPDATE RecyclePickups SET status='collected' WHERE pickup_id=?",
                     (pickup_id,))
        for c in conn.execute("SELECT DISTINCT contributor_id FROM RecycleItems WHERE "
                              "pickup_id=?", (pickup_id,)).fetchall():
            _notify_conn(conn, c[0], "recycle_collected",
                         {"message": f"Your recycled books were collected by "
                                     f"{p['business_name']}.", "pickup_id": pickup_id})
    log_audit(actor["user_id"], "recycle_collected", "recycle_pickup", pickup_id, None)


def recycler_weigh(pickup_id: int, actor: dict, actual_kg: float) -> dict:
    """FR-30/31: weighed kg replaces estimates in impact and payment. +20 points per book
    (500 per month cap), once per item."""
    p = get_pickup(pickup_id)
    _require_pickup_authority(actor, p)
    if p["status"] != "collected":
        raise ServiceError("Confirm collection before entering the weight.")
    if not actual_kg or actual_kg <= 0:
        raise ServiceError("Enter the weighed kilograms, for example 19.6.")
    with db.connect() as conn:
        conn.execute("UPDATE RecyclePickups SET status='weighed', actual_kg=? WHERE pickup_id=?",
                     (round(float(actual_kg), 2), pickup_id))
        items = conn.execute("SELECT item_id, contributor_id, points_awarded FROM RecycleItems "
                             "WHERE pickup_id=?", (pickup_id,)).fetchall()
    awarded = 0
    for it in items:
        if it["points_awarded"]:
            continue
        got = award_points(it["contributor_id"], config.POINTS_RECYCLE_PER_BOOK, "recycle",
                           "recycle_item", it["item_id"], return_delta=True)
        with db.connect() as conn:
            conn.execute("UPDATE RecycleItems SET points_awarded=? WHERE item_id=?",
                         (got, it["item_id"]))
        awarded += got
    _check_cluster_badge(p["cluster_id"])
    log_audit(actor["user_id"], "recycle_weighed", "recycle_pickup", pickup_id,
              f"{actual_kg} kg weighed")
    return get_pickup(pickup_id)


def recycler_record_payment(pickup_id: int, actor: dict) -> dict:
    """FR-31: payment to the school cluster is a simulated Payment record."""
    from app import payments
    p = get_pickup(pickup_id)
    _require_pickup_authority(actor, p)
    if p["status"] != "weighed":
        raise ServiceError("Enter the weighed kg before recording the payment.")
    amount = int(rules.round_half_up(p["actual_kg"] * p["rate_per_kg_ngn"]))
    ref = payments.record_recycler_payment(pickup_id, amount)
    with db.connect() as conn:
        conn.execute("UPDATE RecyclePickups SET status='paid', paid_ngn=?, payment_reference=? "
                     "WHERE pickup_id=?", (amount, ref, pickup_id))
    log_audit(actor["user_id"], "recycle_paid_simulated", "recycle_pickup", pickup_id,
              f"{rules.naira(amount)} simulated, ref {ref}")
    return get_pickup(pickup_id)


def _check_cluster_badge(cluster_id: str) -> None:
    with db.connect() as conn:
        kg = conn.execute("SELECT COALESCE(SUM(actual_kg),0) FROM RecyclePickups WHERE "
                          "cluster_id=? AND status IN ('weighed','paid')", (cluster_id,)).fetchone()[0]
    if kg >= config.SCHOOL_CLUSTER_BADGE_KG:
        with db.connect() as conn:
            done = conn.execute("SELECT 1 FROM AuditLog WHERE action='cluster_badge' AND reason=?",
                                (cluster_id,)).fetchone()
        if not done:
            log_audit(None, "cluster_badge", "cluster", None, cluster_id)


def recycler_pickups(actor: dict) -> list[dict]:
    with db.connect() as conn:
        if actor.get("role") == "platform_admin":
            rows = conn.execute("SELECT pickup_id FROM RecyclePickups WHERE status IN "
                                "('scheduled','collected','weighed') ORDER BY scheduled_date")
        else:
            rows = conn.execute(
                "SELECT p.pickup_id FROM RecyclePickups p JOIN Recyclers r ON "
                "r.recycler_id=p.recycler_id WHERE r.user_id=? AND p.status IN "
                "('scheduled','collected','weighed','paid') ORDER BY p.status='paid', "
                "p.scheduled_date DESC LIMIT 30", (actor["user_id"],))
        ids = [r[0] for r in rows]
    return [get_pickup(i) for i in ids]


def user_recycle_items(user_id: int) -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT i.*, p.status AS pickup_status, p.cluster_id, p.scheduled_date, b.title "
            "FROM RecycleItems i JOIN RecyclePickups p ON p.pickup_id=i.pickup_id "
            "LEFT JOIN Books b ON b.book_id=i.book_id WHERE i.contributor_id=? "
            "ORDER BY i.created_at DESC", (user_id,))]


# ======================================================================================
# Loop Points (FR-33 to FR-35, Section 9.3)
# ======================================================================================

def points_balance(user_id: int, conn=None) -> int:
    own = conn is None
    conn = conn or db.connect()
    try:
        bal = conn.execute("SELECT COALESCE(SUM(delta),0) FROM LoopPoints WHERE user_id=? AND "
                           "(expires_at IS NULL OR expires_at > ?)",
                           (user_id, now_iso())).fetchone()[0]
    finally:
        if own:
            conn.close()
    return int(bal)


def award_points(user_id: int, delta: int, reason: str, ref_type: str | None,
                 ref_id: int | None, return_delta: bool = False) -> int:
    """Writes one ledger row; balance is derived, never typed (FR-33)."""
    with db.connect() as conn:
        if reason == "recycle" and delta > 0:
            month = now().strftime("%Y-%m")
            used = conn.execute("SELECT COALESCE(SUM(delta),0) FROM LoopPoints WHERE user_id=? "
                                "AND reason='recycle' AND substr(created_at,1,7)=?",
                                (user_id, month)).fetchone()[0]
            delta = max(0, min(delta, config.POINTS_RECYCLE_MONTHLY_CAP - used))
            if delta == 0:
                return 0 if return_delta else points_balance(user_id, conn)
        if reason in ("sale_complete", "buy_complete", "donate") and conn.execute(
                "SELECT 1 FROM LoopPoints WHERE user_id=? AND reason=? AND ref_type=? AND "
                "ref_id=?", (user_id, reason, ref_type, ref_id)).fetchone():
            return 0 if return_delta else points_balance(user_id, conn)  # once only
        created = now()
        expires = iso(created + timedelta(days=365)) if delta > 0 else None
        conn.execute("INSERT INTO LoopPoints (user_id, delta, reason, ref_type, ref_id, "
                     "created_at, expires_at) VALUES (?,?,?,?,?,?,?)",
                     (user_id, delta, reason, ref_type, ref_id, iso(created), expires))
        bal = points_balance(user_id, conn)
        conn.execute("UPDATE Users SET loop_points_balance=? WHERE user_id=?", (bal, user_id))
        if delta > 0:
            _notify_conn(conn, user_id, "points_earned",
                         {"message": f"You earned {delta} Loop Points."})
    return delta if return_delta else bal


def reverse_points_for(ref_type: str, ref_id: int) -> None:
    """Section 9.3: reversals are new ledger entries, never edits."""
    with db.connect() as conn:
        rows = conn.execute("SELECT user_id, SUM(delta) FROM LoopPoints WHERE ref_type=? AND "
                            "ref_id=? AND reason != 'reversal' GROUP BY user_id",
                            (ref_type, ref_id)).fetchall()
        already = {r[0]: r[1] for r in conn.execute(
            "SELECT user_id, SUM(delta) FROM LoopPoints WHERE ref_type=? AND ref_id=? AND "
            "reason='reversal' GROUP BY user_id", (ref_type, ref_id))}
    for uid, total in rows:
        net = total + already.get(uid, 0)
        if net:
            award_points(uid, -net, "reversal", ref_type, ref_id)


def points_history(user_id: int) -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM LoopPoints WHERE user_id=? ORDER BY created_at DESC, entry_id DESC",
            (user_id,))]


def term_start_date(d: date | None = None) -> date:
    return ml.term_start(d or now().date())


def leaderboard(kind: str, period: str, user: dict | None = None) -> dict:
    """FR-35: top 10 + the current user's rank. First name + last initial only."""
    since = iso(datetime.combine(term_start_date(), datetime.min.time())) \
        if period == "This term" else "0000"
    with db.connect() as conn:
        if kind == "Schools by kg recycled":
            rows = conn.execute(
                "SELECT s.school_id AS id, s.name AS name, s.state, "
                "COALESCE(SUM(i.est_kg * p.actual_kg / NULLIF(p.est_kg,0)),0) AS score "
                "FROM Schools s LEFT JOIN Users u ON u.school_id=s.school_id "
                "LEFT JOIN RecycleItems i ON i.contributor_id=u.user_id "
                "LEFT JOIN RecyclePickups p ON p.pickup_id=i.pickup_id AND p.status IN "
                "('weighed','paid') AND i.created_at>=? GROUP BY s.school_id "
                "ORDER BY score DESC", (since,)).fetchall()
            ranked = [{"id": r["id"], "name": r["name"], "detail": r["state"],
                       "score": round(r["score"] or 0, 1)} for r in rows]
            me = user.get("school_id") if user else None
        else:
            where, args = "", []
            if kind == "Students in my school" and user and user.get("school_id"):
                where, args = " AND u.school_id=?", [user["school_id"]]
            elif kind == "Students in my state" and user and user.get("state"):
                where, args = " AND u.state=?", [user["state"]]
            rows = conn.execute(
                "SELECT u.user_id AS id, u.full_name, u.role, s.name AS school, "
                "COALESCE(SUM(CASE WHEN lp.delta>0 AND lp.created_at>=? THEN lp.delta END),0) "
                "AS score FROM Users u LEFT JOIN LoopPoints lp ON lp.user_id=u.user_id "
                "LEFT JOIN Schools s ON s.school_id=u.school_id WHERE u.role='student'" + where +
                " GROUP BY u.user_id ORDER BY score DESC, u.user_id", [since, *args]).fetchall()
            ranked = [{"id": r["id"], "name": display_name(dict(r)), "detail": r["school"] or "",
                       "score": int(r["score"])} for r in rows]
            me = user.get("user_id") if user else None
    for i, r in enumerate(ranked, start=1):
        r["rank"] = i
    mine = next((r for r in ranked if r["id"] == me), None)
    return {"top": ranked[:10], "me": mine, "total": len(ranked)}


# ======================================================================================
# Impact (Section 10.2, FR-41) and forecast (FR-40)
# ======================================================================================

COMPLETED = ("completed", "payout_simulated_recorded")


def get_impact() -> dict:
    """Live totals computed from Orders and RecyclePickups only - never typed in."""
    with db.connect() as conn:
        o = conn.execute(
            f"""SELECT COUNT(*) AS n, COALESCE(SUM(b.new_price_ngn - o.price_ngn),0) AS saved,
                COALESCE(SUM(b.est_weight_kg),0) AS kg_kept,
                COALESCE(SUM(CASE WHEN l.is_donation=1 THEN 1 ELSE 0 END),0) AS donations
                FROM Orders o JOIN Listings l ON l.listing_id=o.listing_id
                JOIN Books b ON b.book_id=l.book_id WHERE o.status IN {COMPLETED}""").fetchone()
        r = conn.execute(
            """SELECT COALESCE(SUM(p.actual_kg),0) AS kg,
               (SELECT COUNT(*) FROM RecycleItems i JOIN RecyclePickups p2
                  ON p2.pickup_id=i.pickup_id WHERE p2.status IN ('weighed','paid')) AS books
               FROM RecyclePickups p WHERE p.status IN ('weighed','paid')""").fetchone()
        gf = conn.execute(
            """SELECT COUNT(*) AS n, COALESCE(SUM(o.sponsor_funded),0) AS sponsored
               FROM Orders o JOIN Listings l ON l.listing_id=o.listing_id
               JOIN Users u ON u.user_id=o.buyer_id
               WHERE l.girls_first_until > o.created_at AND u.gender='female'
               AND o.status NOT IN ('cancelled','expired','refunded')""").fetchone()
        schools = conn.execute(
            f"""SELECT COUNT(DISTINCT school_id) FROM (
                SELECT pickup_school_id AS school_id FROM Listings WHERE status='live'
                UNION SELECT pickup_school_id FROM Orders WHERE status IN {COMPLETED})""").fetchone()[0]
        live = conn.execute("SELECT COUNT(*) FROM Listings WHERE status='live'").fetchone()[0]
    kg_recycled = float(r["kg"])
    kg_kept = float(o["kg_kept"])
    co2 = (kg_recycled + kg_kept) * config.CO2_KG_PER_KG_PAPER
    return {
        "books_recirculated": o["n"], "donations_completed": o["donations"],
        "books_recycled": r["books"], "naira_saved": int(o["saved"]),
        "kg_recycled_weighed": rules.round_half_up(kg_recycled, 1),
        "kg_kept_in_use_est": rules.round_half_up(kg_kept, 1),
        "co2_avoided_kg_est": rules.round_half_up(co2, 1),
        "girls_first_reservations": gf["n"], "sponsor_funded_books": int(gf["sponsored"]),
        "active_schools": schools, "live_listings": live,
        "labels": {"co2": "modelled estimate", "prices": "demo seed data"},
    }


def impact_breakdowns() -> dict:
    with db.connect() as conn:
        by_state = [dict(r) for r in conn.execute(
            f"""SELECT s.state, COUNT(*) AS books FROM Orders o JOIN Schools s
                ON s.school_id=o.pickup_school_id WHERE o.status IN {COMPLETED}
                GROUP BY s.state ORDER BY books DESC""")]
        by_subject = [dict(r) for r in conn.execute(
            f"""SELECT b.subject, SUM(b.new_price_ngn - o.price_ngn) AS naira_saved
                FROM Orders o JOIN Listings l ON l.listing_id=o.listing_id
                JOIN Books b ON b.book_id=l.book_id WHERE o.status IN {COMPLETED}
                GROUP BY b.subject ORDER BY naira_saved DESC""")]
        by_cluster = [dict(r) for r in conn.execute(
            """SELECT cluster_id AS cluster, ROUND(SUM(actual_kg),1) AS kg FROM RecyclePickups
               WHERE status IN ('weighed','paid') GROUP BY cluster_id ORDER BY kg DESC""")]
        triage = [dict(r) for r in conn.execute(
            "SELECT triage, COUNT(*) AS n FROM Listings GROUP BY triage")]
    return {"by_state": by_state, "by_subject": by_subject, "by_cluster": by_cluster,
            "triage": triage}


def snapshot_impact() -> str:
    payload = get_impact()
    ts = now_iso()
    with db.connect() as conn:
        conn.execute("INSERT INTO ImpactSnapshots (taken_at, payload_json) VALUES (?,?)",
                     (ts, json.dumps(payload)))
        conn.execute("DELETE FROM ImpactSnapshots WHERE snapshot_id NOT IN (SELECT snapshot_id "
                     "FROM ImpactSnapshots ORDER BY snapshot_id DESC LIMIT 20)")
    return ts


_forecast_cache: dict = {"t": 0.0, "v": None}


def forecast_cell_stats() -> list[dict]:
    since = iso(now() - timedelta(days=180))
    with db.connect() as conn:
        live = conn.execute("SELECT s.state, b.subject, b.exam_tag FROM Listings l JOIN Books b "
                            "ON b.book_id=l.book_id JOIN Schools s ON s.school_id="
                            "l.pickup_school_id WHERE l.status='live'").fetchall()
        orders = conn.execute(
            f"SELECT s.state, b.subject, b.exam_tag FROM Orders o JOIN Listings l ON "
            f"l.listing_id=o.listing_id JOIN Books b ON b.book_id=l.book_id JOIN Schools s ON "
            f"s.school_id=o.pickup_school_id WHERE o.status IN {COMPLETED} AND o.created_at>=?",
            (since,)).fetchall()
    cells = {(st_, g): {"state": st_, "group": g, "live_listings": 0, "completed_orders": 0}
             for st_ in config.STATES for g in config.SUBJECT_GROUP_ORDER}
    for r in live:
        key = (r["state"], config.subject_group(r["subject"], r["exam_tag"]))
        if key in cells:
            cells[key]["live_listings"] += 1
    for r in orders:
        key = (r["state"], config.subject_group(r["subject"], r["exam_tag"]))
        if key in cells:
            cells[key]["completed_orders"] += 1
    return list(cells.values())


def get_forecast(max_age_s: float = 60) -> dict:
    """FR-40: state x subject-group cells with label, listings needed and 2 drivers."""
    if _forecast_cache["v"] is not None and time.time() - _forecast_cache["t"] < max_age_s:
        return _forecast_cache["v"]
    result = ml.forecast_cells(forecast_cell_stats(), now().date())
    _forecast_cache.update(t=time.time(), v=result)
    return result


def invalidate_caches() -> None:
    _forecast_cache.update(t=0.0, v=None)


# ======================================================================================
# Notifications (FR-44) - notify() is the ONLY entry point
# ======================================================================================

def _notify_conn(conn, user_id: int | None, event: str, payload: dict) -> None:
    if not user_id:
        return
    conn.execute("INSERT INTO Notifications (user_id, event, message, payload, created_at) "
                 "VALUES (?,?,?,?,?)", (user_id, event, payload.get("message", event),
                                        json.dumps(payload), now_iso()))
    conn.execute("DELETE FROM Notifications WHERE user_id=? AND notification_id NOT IN "
                 "(SELECT notification_id FROM Notifications WHERE user_id=? ORDER BY "
                 "notification_id DESC LIMIT 50)", (user_id, user_id))


def notify(user_id: int | None, event: str, payload: dict) -> None:
    """In-app only for the demo. SMS/email can be added here later without other changes."""
    with db.connect() as conn:
        _notify_conn(conn, user_id, event, payload)


def notifications_for(user_id: int) -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM Notifications WHERE user_id=? ORDER BY notification_id DESC LIMIT 50",
            (user_id,))]


def unread_count(user_id: int) -> int:
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM Notifications WHERE user_id=? AND is_read=0",
                            (user_id,)).fetchone()[0]


def mark_read(user_id: int) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE Notifications SET is_read=1 WHERE user_id=?", (user_id,))


# ======================================================================================
# Audit, admin queue, verification and admin actions (FR-42, FR-45, NFR-16)
# ======================================================================================

def log_audit(actor_id: int | None, action: str, ref_type: str | None, ref_id: int | None,
              reason: str | None) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO AuditLog (actor_id, action, ref_type, ref_id, reason, "
                     "created_at) VALUES (?,?,?,?,?,?)",
                     (actor_id, action, ref_type, ref_id, reason, now_iso()))


def queue_admin(kind: str, ref_type: str, ref_id: int | None, detail: str) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO AdminQueue (kind, ref_type, ref_id, detail, created_at) "
                     "VALUES (?,?,?,?,?)", (kind, ref_type, ref_id, detail, now_iso()))


def admin_queue(status: str = "open") -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM AdminQueue WHERE status=? ORDER BY item_id DESC", (status,))]


def resolve_queue_item(item_id: int, actor: dict) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE AdminQueue SET status='resolved', resolved_at=?, resolved_by=? "
                     "WHERE item_id=?", (now_iso(), actor["user_id"], item_id))


def pending_verifications(school_id: int) -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT user_id, full_name, class_level, created_at, status FROM Users WHERE "
            "school_id=? AND role='student' AND status IN ('badge_pending','active') ORDER BY "
            "created_at", (school_id,))]


def decide_verification(actor: dict, user_id: int, approve: bool, reason: str = "") -> None:
    """FR-42: one tap each. Approval grants the badge; it never gates access."""
    target = get_user(user_id)
    if not target:
        raise ServiceError("We could not find that student.")
    _require_school_authority(actor, target["school_id"], allow_helpers=False)
    if not (get_school(target["school_id"]) or {}).get("verified"):
        raise ServiceError("BookLoop must verify this school before it can give badges.")
    if not approve and not (reason or "").strip():
        raise ServiceError("Add a reason so the student knows what to fix.")
    status = "badge_verified" if approve else "badge_rejected"
    with db.connect() as conn:
        conn.execute("UPDATE Users SET status=?, badge_reason=?, badge_decided_at=? WHERE "
                     "user_id=? AND status != 'suspended'", (status, reason or None, now_iso(),
                                                             user_id))
    log_audit(actor["user_id"], "verification_" + ("approved" if approve else "rejected"),
              "user", user_id, reason or "Approved")
    notify(user_id, "verification_" + ("approved" if approve else "rejected"),
           {"message": "Your school approved your Verified by school badge." if approve else
            f"Your school did not verify your badge: {reason}. You can apply again in 7 days. "
            "You can still list, buy and recycle."})


def reapply_badge(user: dict) -> None:
    decided = parse(user.get("badge_decided_at"))
    if user.get("status") != "badge_rejected":
        raise ServiceError("Your badge is not in a rejected state.")
    if decided and now() - decided < timedelta(days=7):
        raise ServiceError("You can apply again 7 days after the decision.")
    with db.connect() as conn:
        conn.execute("UPDATE Users SET status='badge_pending' WHERE user_id=?", (user["user_id"],))


def school_pickups(school_id: int | None) -> list[dict]:
    with db.connect() as conn:
        q = ("SELECT order_id FROM Orders WHERE status IN ('paid_simulated','dropped_at_school',"
             "'disputed') AND is_seed_history=0")
        args: tuple = ()
        if school_id:
            q += " AND pickup_school_id=?"
            args = (school_id,)
        ids = [r[0] for r in conn.execute(q + " ORDER BY created_at", args)]
    return [get_order(i) for i in ids]


def school_totals(school_id: int) -> dict:
    with db.connect() as conn:
        sold = conn.execute(f"SELECT COUNT(*) FROM Orders WHERE pickup_school_id=? AND status IN "
                            f"{COMPLETED}", (school_id,)).fetchone()[0]
        live = conn.execute("SELECT COUNT(*) FROM Listings WHERE pickup_school_id=? AND "
                            "status='live'", (school_id,)).fetchone()[0]
        students = conn.execute("SELECT COUNT(*) FROM Users WHERE school_id=? AND role='student'",
                                (school_id,)).fetchone()[0]
        kg = conn.execute("SELECT COALESCE(SUM(i.est_kg),0) FROM RecycleItems i JOIN Users u ON "
                          "u.user_id=i.contributor_id WHERE u.school_id=?",
                          (school_id,)).fetchone()[0]
        fees = conn.execute(f"SELECT COALESCE(SUM(school_fee_ngn),0) FROM Orders WHERE "
                            f"pickup_school_id=? AND status IN {COMPLETED}",
                            (school_id,)).fetchone()[0]
        self_service = conn.execute(f"SELECT COUNT(*) FROM Orders WHERE pickup_school_id=? AND "
                                    f"handover_mode='self_service' AND status IN {COMPLETED}",
                                    (school_id,)).fetchone()[0]
    return {"books_sold": sold, "live_listings": live, "students": students,
            "kg_contributed": round(kg, 1), "fees_earned": int(fees),
            "self_service_handovers": self_service}


def stalled_handovers(days: int = config.STALLED_HANDOVER_DAYS) -> list[dict]:
    """Bottleneck watch: paid orders still not handed over after N days, per pickup point."""
    cutoff = iso(now() - timedelta(days=days))
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT s.name AS pickup_point, s.kind, s.state, COUNT(*) AS waiting, "
            "MIN(o.paid_at) AS oldest_paid FROM Orders o JOIN Schools s ON "
            "s.school_id=o.pickup_school_id WHERE o.status IN ('paid_simulated',"
            "'dropped_at_school') AND o.paid_at < ? AND o.is_seed_history=0 "
            "GROUP BY s.school_id ORDER BY waiting DESC", (cutoff,)).fetchall()
    return [dict(r) for r in rows]


def school_fee_pct() -> float:
    with db.connect() as conn:
        r = conn.execute("SELECT value FROM Settings WHERE key='school_fee_pct'").fetchone()
    return float(r[0]) if r else config.SCHOOL_FEE_PCT


def set_school_fee(actor: dict, pct: float) -> None:
    """Sustainability: pickup points (schools, hubs) earn a handling share of each sale."""
    if actor.get("role") != "platform_admin":
        raise ServiceError(config.ACCESS_DENIED)
    if not 0 <= pct <= config.SCHOOL_FEE_PCT_MAX:
        raise ServiceError("The pickup-point fee must be between 0% and 4%.")
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO Settings VALUES ('school_fee_pct', ?)", (str(pct),))
    log_audit(actor["user_id"], "school_fee_changed", "settings", None, f"{pct}%")


def admin_overview() -> dict:
    with db.connect() as conn:
        def grouped(q):
            return {r[0]: r[1] for r in conn.execute(q)}
        return {
            "users_by_status": grouped("SELECT status, COUNT(*) FROM Users GROUP BY status"),
            "users_by_role": grouped("SELECT role, COUNT(*) FROM Users GROUP BY role"),
            "listings_by_triage": grouped("SELECT triage, COUNT(*) FROM Listings WHERE status IN "
                                          "('live','reserved','paused') GROUP BY triage"),
            "orders_by_state": grouped("SELECT status, COUNT(*) FROM Orders GROUP BY status"),
            "pools": [dict(r) for r in conn.execute(
                "SELECT p.cluster_id, p.status, p.scheduled_date, COUNT(i.item_id) AS items, "
                "ROUND(COALESCE(SUM(i.est_kg),0),2) AS est_kg FROM RecyclePickups p LEFT JOIN "
                "RecycleItems i ON i.pickup_id=p.pickup_id WHERE p.status IN ('pooled',"
                "'scheduled','collected') GROUP BY p.pickup_id ORDER BY p.cluster_id")],
            "disputes": [dict(r) for r in conn.execute(
                "SELECT * FROM Disputes WHERE status='open' ORDER BY created_at")],
        }


def list_users(limit: int = 200) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT u.user_id, u.full_name, u.role, u.email, u.status, "
                            "u.state, s.name AS school FROM Users u LEFT JOIN Schools s ON "
                            "s.school_id=u.school_id ORDER BY u.user_id LIMIT ?", (limit,))
        return [dict(r) for r in rows]


def suspend(actor: dict, kind: str, ref_id: int, reason: str, undo: bool = False) -> None:
    """FR-45: suspend a user, listing or recycler with a logged reason."""
    if actor.get("role") != "platform_admin":
        raise ServiceError(config.ACCESS_DENIED)
    if not (reason or "").strip():
        raise ServiceError("Add a reason - it is kept in the audit log.")
    with db.connect() as conn:
        if kind == "user":
            conn.execute("UPDATE Users SET status=? WHERE user_id=?",
                         ("active" if undo else "suspended", ref_id))
            if undo:
                conn.execute("UPDATE Users SET listing_rights_suspended=0 WHERE user_id=?",
                             (ref_id,))
        elif kind == "listing":
            conn.execute("UPDATE Listings SET status=? WHERE listing_id=? AND status IN "
                         "('live','paused','suspended')", ("live" if undo else "suspended", ref_id))
        elif kind == "recycler":
            conn.execute("UPDATE Recyclers SET suspended=? WHERE recycler_id=?",
                         (0 if undo else 1, ref_id))
            if not undo:
                _reroute_pools(conn, ref_id)
        else:
            raise ServiceError("Unknown item.")
    log_audit(actor["user_id"], ("unsuspend_" if undo else "suspend_") + kind, kind, ref_id,
              reason)


def _reroute_pools(conn, recycler_id: int) -> None:
    """Edge case: recycler suspends mid-pool -> next nearest verified recycler."""
    pools = conn.execute("SELECT pickup_id, cluster_id FROM RecyclePickups WHERE recycler_id=? "
                         "AND status IN ('pooled','scheduled')", (recycler_id,)).fetchall()
    for p in pools:
        options = [o for o in nearest_recyclers(p["cluster_id"]) if o["recycler_id"] != recycler_id]
        new = options[0]["recycler_id"] if options else None
        conn.execute("UPDATE RecyclePickups SET recycler_id=? WHERE pickup_id=?",
                     (new, p["pickup_id"]))
        for c in conn.execute("SELECT DISTINCT contributor_id FROM RecycleItems WHERE "
                              "pickup_id=?", (p["pickup_id"],)).fetchall():
            _notify_conn(conn, c[0], "recycle_rerouted",
                         {"message": "Your cluster's recycler is no longer available, so your "
                                     "books will go to the next nearest verified recycler."})


def list_recyclers() -> list[dict]:
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM Recyclers ORDER BY recycler_id")]
    for r in rows:
        r["gross_rate_per_kg_ngn"] = int(rules.round_half_up(
            r["rate_per_kg_ngn"] / (1 - config.RECYCLER_COORDINATION_FEE_PCT / 100)))
    return rows


def save_recycler(actor: dict, *, recycler_id: int | None, business_name: str,
                  contact_name: str, state: str, clusters: list[str], rate: int,
                  lat: float | None, lon: float | None, verified: bool, note: str,
                  account_email: str = "") -> None:
    """FR-32: verification needs business name, contact, clusters and an admin note."""
    if actor.get("role") != "platform_admin":
        raise ServiceError(config.ACCESS_DENIED)
    account = get_user_by_email(account_email) if (account_email or "").strip() else None
    if (account_email or "").strip() and (not account or account["role"] != "recycler"):
        raise ServiceError("No Recycler account uses that email. Ask them to sign up first.")
    if verified and not (business_name and contact_name and clusters and note):
        raise ServiceError("To verify, add the business name, contact person, clusters served "
                           "and a verification note.")
    with db.connect() as conn:
        if recycler_id:
            conn.execute("UPDATE Recyclers SET business_name=?, contact_name=?, state=?, "
                         "clusters_served=?, rate_per_kg_ngn=?, lat=?, lon=?, verified=?, "
                         "verification_note=? WHERE recycler_id=?",
                         (business_name, contact_name, state, json.dumps(clusters), int(rate),
                          lat, lon, int(verified), note, recycler_id))
        else:
            cur = conn.execute("INSERT INTO Recyclers (business_name, contact_name, state, "
                               "clusters_served, rate_per_kg_ngn, lat, lon, verified, "
                               "verification_note) VALUES (?,?,?,?,?,?,?,?,?)",
                               (business_name, contact_name, state, json.dumps(clusters),
                                int(rate), lat, lon, int(verified), note))
            recycler_id = cur.lastrowid
        if account:
            conn.execute("UPDATE Recyclers SET user_id=? WHERE recycler_id=?",
                         (account["user_id"], recycler_id))
    log_audit(actor["user_id"], "recycler_saved", "recycler", recycler_id,
              f"verified={verified}, rate={rate}: {note}")


def save_school(actor: dict, school_id: int, *, verified: bool, lat: float | None,
                lon: float | None) -> None:
    if actor.get("role") != "platform_admin":
        raise ServiceError(config.ACCESS_DENIED)
    with db.connect() as conn:
        conn.execute("UPDATE Schools SET verified=?, lat=?, lon=? WHERE school_id=?",
                     (int(verified), lat, lon, school_id))
    log_audit(actor["user_id"], "school_saved", "school", school_id,
              f"verified={verified}, coords=({lat}, {lon})")


def approve_catalogue(actor: dict, book_id: int, new_price: int) -> None:
    if actor.get("role") != "platform_admin":
        raise ServiceError(config.ACCESS_DENIED)
    with db.connect() as conn:
        conn.execute("UPDATE Books SET catalogue_status='verified', new_price_ngn=? WHERE "
                     "book_id=?", (int(new_price), book_id))
    log_audit(actor["user_id"], "catalogue_approved", "book", book_id, f"new price {new_price}")


def set_commission(actor: dict, pct: float) -> None:
    if actor.get("role") != "platform_admin":
        raise ServiceError(config.ACCESS_DENIED)
    if not config.COMMISSION_PCT_MIN <= pct <= config.COMMISSION_PCT_MAX:
        raise ServiceError("Commission must be between 5% and 10%.")
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO Settings VALUES ('commission_pct', ?)", (str(pct),))
    log_audit(actor["user_id"], "commission_changed", "settings", None, f"{pct}%")


def audit_log(limit: int = 100) -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM AuditLog ORDER BY log_id DESC LIMIT ?", (limit,))]


# ======================================================================================
# Sponsor (FR-39, FR-46)
# ======================================================================================

def sponsor_balance(sponsor_id: int | None = None) -> int:
    with db.connect() as conn:
        if sponsor_id:
            r = conn.execute("SELECT COALESCE(SUM(delta_ngn),0) FROM SponsorLedger WHERE "
                             "sponsor_id=?", (sponsor_id,)).fetchone()
        else:
            r = conn.execute("SELECT COALESCE(SUM(delta_ngn),0) FROM SponsorLedger").fetchone()
    return int(r[0])


def default_sponsor_id() -> int | None:
    with db.connect() as conn:
        r = conn.execute("SELECT sponsor_id, SUM(delta_ngn) AS bal FROM SponsorLedger GROUP BY "
                         "sponsor_id ORDER BY bal DESC LIMIT 1").fetchone()
    return r["sponsor_id"] if r else None


def sponsor_dashboard(sponsor_id: int) -> dict:
    """FR-46: fund balance, books funded, spend by state/subject. No student data."""
    with db.connect() as conn:
        funded = [dict(r) for r in conn.execute(
            """SELECT s.state, b.subject, o.price_ngn, o.created_at FROM Orders o
               JOIN Listings l ON l.listing_id=o.listing_id JOIN Books b ON b.book_id=l.book_id
               JOIN Schools s ON s.school_id=o.pickup_school_id
               WHERE o.sponsor_funded=1 AND o.sponsor_id=? AND o.status NOT IN
               ('cancelled','expired','refunded')""", (sponsor_id,))]
        ledger = [dict(r) for r in conn.execute(
            "SELECT delta_ngn, reason, payment_reference, created_at FROM SponsorLedger WHERE "
            "sponsor_id=? ORDER BY entry_id DESC", (sponsor_id,))]
    by_state: dict = {}
    by_subject: dict = {}
    for f in funded:
        by_state[f["state"]] = by_state.get(f["state"], 0) + f["price_ngn"]
        by_subject[f["subject"]] = by_subject.get(f["subject"], 0) + f["price_ngn"]
    return {"balance": sponsor_balance(sponsor_id), "books_funded": len(funded),
            "spend_by_state": by_state, "spend_by_subject": by_subject, "ledger": ledger}


def sponsor_eligible(order: dict, buyer: dict) -> bool:
    """FR-39: windowed listing reserved by an eligible buyer, fund can cover it."""
    if not order["girls_first_reservation"] or buyer.get("gender") != "female":
        return False
    if order["status"] not in ("reserved_unpaid", "payment_pending"):
        return False
    with db.connect() as conn:
        used = conn.execute("SELECT COUNT(*) FROM Orders WHERE buyer_id=? AND sponsor_funded=1 "
                            "AND created_at>=? AND status NOT IN ('cancelled','expired',"
                            "'refunded')", (buyer["user_id"], iso(datetime.combine(
                                term_start_date(), datetime.min.time())))).fetchone()[0]
    sid = default_sponsor_id()
    return used < 2 and sid is not None and sponsor_balance(sid) >= order["price_ngn"]


# ======================================================================================
# Maintenance: reservation and listing expiry, pools (FR-10, FR-23, FR-24, FR-30)
# ======================================================================================

_last_maintenance = {"t": 0.0}


def run_maintenance(force: bool = False) -> None:
    if not force and time.time() - _last_maintenance["t"] < 20:
        return
    _last_maintenance["t"] = time.time()
    from app import payments
    t = now()
    with db.connect() as conn:
        stale = conn.execute("SELECT order_id, listing_id FROM Orders WHERE status IN "
                             "('reserved_unpaid','payment_pending') AND reserved_until < ?",
                             (iso(t),)).fetchall()
        for o in stale:
            conn.execute("UPDATE Payments SET status='simulated_failed', raw_status="
                         "'window_expired', updated_at=? WHERE order_id=? AND "
                         "status='simulated_pending'", (iso(t), o["order_id"]))
            transition(conn, o["order_id"], "expire_unpaid", None,
                       "30-minute simulated checkout window ended")
            conn.execute("UPDATE Listings SET status='live' WHERE listing_id=? AND "
                         "status='reserved'", (o["listing_id"],))
        uncollected = conn.execute(
            "SELECT order_id, buyer_id FROM Orders WHERE status IN ('paid_simulated',"
            "'dropped_at_school') AND is_seed_history=0 AND paid_at < ?",
            (iso(t - timedelta(days=config.COLLECTION_WINDOW_DAYS)),)).fetchall()
        reminders = conn.execute(
            "SELECT order_id, buyer_id FROM Orders WHERE status='dropped_at_school' AND "
            "paid_at < ? AND paid_at >= ?",
            (iso(t - timedelta(days=config.COLLECTION_WINDOW_DAYS - 1)),
             iso(t - timedelta(days=config.COLLECTION_WINDOW_DAYS)))).fetchall()
        for r in reminders:
            if not conn.execute("SELECT 1 FROM Notifications WHERE user_id=? AND "
                                "event='order_expiring' AND payload LIKE ?",
                                (r["buyer_id"], f'%"order_id": {r["order_id"]}%')).fetchone():
                _notify_conn(conn, r["buyer_id"], "order_expiring",
                             {"message": f"Order #{r['order_id']}: collect your book within 24 "
                                         "hours or it will be refunded.",
                              "order_id": r["order_id"]})
        undropped = conn.execute(
            "SELECT o.order_id, o.seller_id, s.name AS point FROM Orders o JOIN Schools s ON "
            "s.school_id=o.pickup_school_id WHERE o.status='paid_simulated' AND "
            "COALESCE(o.drop_reminded,0)=0 AND o.is_seed_history=0 AND o.paid_at < ?",
            (iso(t - timedelta(days=config.SELLER_DROP_REMINDER_DAYS)),)).fetchall()
        for r in undropped:
            conn.execute("UPDATE Orders SET drop_reminded=1 WHERE order_id=?", (r["order_id"],))
            _notify_conn(conn, r["seller_id"], "drop_reminder",
                         {"message": f"Order #{r['order_id']}: your buyer has paid. Meet them at "
                                     f"{r['point']} and type in their code, or leave the book at "
                                     "the desk. Unhanded books are refunded after 7 days.",
                          "order_id": r["order_id"]})
        expiring = conn.execute(
            "SELECT listing_id, seller_id FROM Listings WHERE status='live' AND expiry_warned=0 "
            "AND created_at < ?", (iso(t - timedelta(days=config.LISTING_EXPIRY_WARNING_DAY)),)
        ).fetchall()
        for lrow in expiring:
            conn.execute("UPDATE Listings SET expiry_warned=1 WHERE listing_id=?",
                         (lrow["listing_id"],))
            _notify_conn(conn, lrow["seller_id"], "listing_expiring",
                         {"message": "One of your listings expires in 7 days. Renew it in one "
                                     "tap from My Books.", "listing_id": lrow["listing_id"]})
        conn.execute("UPDATE Listings SET status='expired' WHERE status='live' AND expires_at < ?",
                     (iso(t),))
    for o in uncollected:
        try:
            payments.refund_payment(o["order_id"], None,
                                    "Not collected within 7 days (FR-24 expiry)", None,
                                    final_status="expired")
        except ServiceError:
            log.exception("Expiry refund failed for order %s", o["order_id"])
    check_pools()
