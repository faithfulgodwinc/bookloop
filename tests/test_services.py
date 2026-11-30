"""Service tests: impact baseline, sell/buy/recycle flows, payments, access (Section 11.2)."""
import time
from datetime import timedelta

import pytest

from app import config, db, payments, services
from tests.conftest import BEST, WORST, user

ADAEZE, TUNDE, MUSA, OKAFOR, GREENPAPER, ADMIN, SPONSOR = 1, 2, 3, 5, 6, 7, 8

APPENDIX_E = {"books_recirculated": 85, "books_recycled": 540, "naira_saved": 312400,
              "kg_recycled_weighed": 243.0, "kg_kept_in_use_est": 38.3,
              "co2_avoided_kg_est": 506.3, "girls_first_reservations": 31,
              "sponsor_funded_books": 9, "active_schools": 8, "live_listings": 120}


def new_student(email="new@example.com", gender="female", school=2):
    return services.register_user(full_name="New Student", role="student", email=email,
                                  password="secret1", school_id=school, class_level="SSS 1",
                                  gender=gender)


def publish(seller, png_bytes, answers=BEST, price=None, book_id=7, donate=False, color=None):
    return services.create_listing(seller, book_id, [png_bytes(color or (10, 90, 30))], answers,
                                   price, seller["school_id"], donate=donate)


def buy_and_pay(buyer, listing_id):
    order = services.create_order(buyer, listing_id, services.resolve_buyer_location(buyer))
    screen = payments.initialize_payment(order["order_id"], buyer)
    payments.confirm_payment(screen["reference"], actor_id=buyer["user_id"])
    return services.get_order(order["order_id"])


# ---- Baseline (AC-10, TC-24, Appendix E) -------------------------------------------

def test_tc24_seed_baseline_matches_appendix_e(fresh_db):
    imp = services.get_impact()
    for k, v in APPENDIX_E.items():
        assert imp[k] == v, k


def test_seed_counts(fresh_db):
    with db.connect() as conn:
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("Books", "Schools", "Recyclers", "Users")}
        gf = conn.execute("SELECT COUNT(*) FROM Listings WHERE status='live' AND "
                          "girls_first_until > ?", (db.now_iso(),)).fetchone()[0]
    assert counts == {"Books": 200, "Schools": 8, "Recyclers": 6, "Users": 30}
    assert gf >= 15


def test_reset_demo_restores_baseline(fresh_db, png_bytes):
    tunde = user(TUNDE)
    lst = publish(tunde, png_bytes)
    buy_and_pay(user(ADAEZE), lst["listing_id"])
    t0 = time.time()
    db.reset_demo()
    assert time.time() - t0 < 30  # NFR-23
    services.invalidate_caches()
    imp = services.get_impact()
    for k, v in APPENDIX_E.items():
        assert imp[k] == v


# ---- Access (FR-65 to FR-70) -------------------------------------------------------

def test_tc39_instant_signup_no_confirmation(fresh_db):
    u = new_student()
    assert u["status"] in ("active", "badge_pending")
    assert services.is_access_active(u)
    logged, err = services.login("new@example.com", "secret1")
    assert err is None and logged["user_id"] == u["user_id"]
    assert "password_hash" not in logged


def test_duplicate_email_offers_sign_in(fresh_db):
    new_student()
    with pytest.raises(services.DuplicateEmail):
        new_student()


def test_tc40_change_email(fresh_db):
    u = new_student()
    msg = services.change_email(u["user_id"], "changed@example.com")
    assert msg == "Your email is now changed@example.com"
    assert services.login("new@example.com", "secret1")[0] is None
    assert services.login("changed@example.com", "secret1")[0]["user_id"] == u["user_id"]


def test_login_lockout_after_five_failures(fresh_db):
    for _ in range(5):
        assert services.login("tunde@demo.bookloop", "wrong")[0] is None
    u, err = services.login("tunde@demo.bookloop", "demo1234")
    assert u is None and "locked" in err


def test_tc19_no_plaintext_passwords(fresh_db):
    with db.connect() as conn:
        hashes = [r[0] for r in conn.execute("SELECT password_hash FROM Users")]
    assert all(h.startswith("pbkdf2_sha256$") for h in hashes)
    assert not any("demo1234" in h for h in hashes)


def test_tc06_unverified_student_lists_and_buys(fresh_db, png_bytes):
    u = new_student()
    assert services.badge_text(u) == "Badge: not yet verified"
    lst = publish(u, png_bytes, book_id=30)
    assert lst["status"] == "live"
    other = services.get_listing(1)
    if other["girls_first_active"]:
        pytest.skip("listing 1 is windowed")
    order = buy_and_pay(u, 1)
    assert order["status"] == "paid_simulated"


def test_tc20_role_guards(fresh_db):
    o = services.create_order(user(ADAEZE), 50)
    with pytest.raises(services.ServiceError, match="do not have access"):
        services.school_admin_drop(o["order_id"], user(TUNDE), "Match")
    with pytest.raises(services.ServiceError, match="do not have access"):
        services.suspend(user(TUNDE), "user", 1, "x")


# ---- Sell flow ---------------------------------------------------------------------

def test_tc04_service_blocks_out_of_band_price(fresh_db, png_bytes):
    with pytest.raises(services.ServiceError, match="must be listed between"):
        publish(user(TUNDE), png_bytes, price=int(5000 * 0.6))


def test_tc02_recycle_book_cannot_publish(fresh_db, png_bytes):
    with pytest.raises(services.ServiceError, match="below 40"):
        publish(user(TUNDE), png_bytes, answers=WORST)


def test_listing_without_photo_blocked(fresh_db):
    with pytest.raises(services.ServiceError, match="cover photo"):
        services.create_listing(user(TUNDE), 7, [], BEST, None, 1)


def test_price_has_three_reasons_and_first_listing_bonus(fresh_db, png_bytes):
    u = new_student(school=1)
    lst = publish(u, png_bytes, book_id=40)
    assert len(lst["price_reasons"]) == 3
    assert services.points_balance(u["user_id"]) == config.POINTS_FIRST_LISTING


def test_photo_compressed_under_300kb(fresh_db):
    import io
    import random
    from PIL import Image
    rnd = random.Random(1)
    w, h = 2400, 1800
    img = Image.new("RGB", (w, h))
    img.putdata([((x * 7 + rnd.randrange(60)) % 256, (y * 3) % 256, rnd.randrange(256))
                 for y in range(h) for x in range(w)])
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    assert len(buf.getvalue()) < config.PHOTO_MAX_UPLOAD_BYTES  # a large but valid upload
    assert len(buf.getvalue()) > config.PHOTO_MAX_BYTES
    out, _h = services.compress_photo(buf.getvalue())
    assert len(out) <= config.PHOTO_MAX_BYTES
    assert Image.open(io.BytesIO(out)).width <= config.PHOTO_MAX_WIDTH


def test_tc21_duplicate_photo_warns_then_flags(fresh_db, png_bytes):
    tunde = user(TUNDE)
    publish(tunde, png_bytes, color=(1, 2, 3))
    with pytest.raises(services.ServiceError, match="DUPLICATE_PHOTO"):
        publish(tunde, png_bytes, book_id=8, color=(1, 2, 3))
    lst = services.create_listing(tunde, 8, [png_bytes((1, 2, 3))], BEST, None, 1,
                                  confirm_duplicate=True)
    assert lst["status"] == "live"
    assert any(q["kind"] == "duplicate_photo" for q in services.admin_queue())


# ---- Buy flow and payments (FR-23 to FR-26, FR-49 to FR-55) -------------------------

def test_tc05_cannot_buy_own_book(fresh_db):
    with pytest.raises(services.ServiceError, match="You cannot buy your own book."):
        services.create_order(user(TUNDE), 101)


def test_order_response_shape_d1(fresh_db):
    o = services.create_order(user(ADAEZE), 101, services.resolve_buyer_location(user(ADAEZE)))
    assert o["price_ngn"] == 3400 and o["commission_ngn"] == 272
    assert o["seller_credit_ngn"] == 3128 and o["school_fee_ngn"] == 0
    assert o["status"] == "reserved_unpaid" and len(o["pickup_code"]) == 4
    assert 2.0 < o["distance_km"] < 3.0 and o["distance_label"] == "2 to 5 km"
    assert services.get_listing(101)["status"] == "reserved"


def test_two_buyers_same_listing(fresh_db):
    services.create_order(user(ADAEZE), 50)
    with pytest.raises(services.ServiceError, match="just reserved"):
        services.create_order(user(MUSA), 50)


def test_tc26_simulated_checkout_success(fresh_db):
    adaeze = user(ADAEZE)
    o = services.create_order(adaeze, 101)
    screen = payments.initialize_payment(o["order_id"], adaeze)
    assert screen["checkout_screen"]["label"] == config.SIM_LABEL
    assert screen["reference"].startswith("BL-SIM-")
    assert services.get_order(o["order_id"])["status"] == "payment_pending"
    pay = payments.confirm_payment(screen["reference"])
    assert pay["status"] == "simulated_success" and pay["mode"] == "simulated"
    assert pay["amount_kobo"] == 340000 and pay["currency"] == "NGN"
    assert services.get_order(o["order_id"])["status"] == "paid_simulated"


def test_tc27_simulated_failure(fresh_db):
    adaeze = user(ADAEZE)
    o = services.create_order(adaeze, 101)
    screen = payments.initialize_payment(o["order_id"], adaeze)
    msg = payments.fail_simulated(screen["reference"])
    assert msg.startswith("Your simulated payment did not go through")
    order = services.get_order(o["order_id"])
    assert order["status"] == "reserved_unpaid" and order["payout"] is None
    # try again inside the window
    screen2 = payments.initialize_payment(o["order_id"], adaeze)
    assert screen2["reference"] != screen["reference"]


def test_tc28_state_survives_reconnect(fresh_db):
    order = buy_and_pay(user(ADAEZE), 101)
    services.invalidate_caches()
    assert services.get_order(order["order_id"])["status"] == "paid_simulated"
    with pytest.raises(services.ServiceError, match="already paid"):
        payments.initialize_payment(order["order_id"], user(ADAEZE))


def test_tc29_tampered_amount_rejected(fresh_db):
    adaeze = user(ADAEZE)
    o = services.create_order(adaeze, 101)
    screen = payments.initialize_payment(o["order_id"], adaeze)
    with pytest.raises(services.ServiceError):
        payments.confirm_payment(screen["reference"], amount_kobo=100)
    assert services.get_order(o["order_id"])["status"] == "reserved_unpaid"
    assert any(q["kind"] == "payment_mismatch" for q in services.admin_queue())
    with pytest.raises(services.ServiceError):
        payments.confirm_payment("BL-SIM-FAKE-REF")


def test_tc30_double_confirmation_is_idempotent(fresh_db):
    adaeze = user(ADAEZE)
    o = services.create_order(adaeze, 101)
    screen = payments.initialize_payment(o["order_id"], adaeze)
    payments.confirm_payment(screen["reference"])
    payments.confirm_payment(screen["reference"])
    with db.connect() as conn:
        paid = conn.execute("SELECT COUNT(*) FROM OrderHistory WHERE order_id=? AND "
                            "to_status='paid_simulated'", (o["order_id"],)).fetchone()[0]
        ok = conn.execute("SELECT COUNT(*) FROM Payments WHERE order_id=? AND "
                          "status='simulated_success'", (o["order_id"],)).fetchone()[0]
    assert paid == 1 and ok == 1


def test_tc07_tc31_full_lifecycle_with_pickup_code(fresh_db):
    adaeze, tunde, okafor = user(ADAEZE), user(TUNDE), user(OKAFOR)
    before_t = services.points_balance(TUNDE)
    before_a = services.points_balance(ADAEZE)
    imp0 = services.get_impact()
    order = buy_and_pay(adaeze, 101)
    with pytest.raises(services.ServiceError):
        services.complete_with_code(order["order_id"], order["pickup_code"], okafor)  # not dropped
    services.school_admin_drop(order["order_id"], okafor, "Match")
    wrong = "0000" if order["pickup_code"] != "0000" else "1111"
    with pytest.raises(services.ServiceError, match="does not match"):
        services.complete_with_code(order["order_id"], wrong, okafor)
    done = services.complete_with_code(order["order_id"], order["pickup_code"], okafor)
    assert done["status"] == "payout_simulated_recorded"
    assert done["payout"]["status"] == "payout_simulated_recorded"
    assert done["payout"]["amount_ngn"] == 3128
    assert services.points_balance(TUNDE) == before_t + 50
    assert services.points_balance(ADAEZE) == before_a + 20
    imp = services.get_impact()
    assert imp["books_recirculated"] == imp0["books_recirculated"] + 1
    assert imp["naira_saved"] == imp0["naira_saved"] + (7500 - 3400)
    # payout and points are never repeated
    with pytest.raises(services.ServiceError):
        services.complete_with_code(order["order_id"], order["pickup_code"], okafor)
    assert services.points_balance(TUNDE) == before_t + 50
    seq = [h["to_status"] for h in done["history"]]
    assert seq == ["reserved_unpaid", "payment_pending", "paid_simulated", "dropped_at_school",
                   "collected", "completed", "payout_simulated_recorded"]
    services.rate_order(order["order_id"], adaeze, 5, "As described")
    with pytest.raises(services.ServiceError):
        services.rate_order(order["order_id"], adaeze, 4, None)


def test_tc08_reservation_and_collection_expiry(fresh_db):
    adaeze = user(ADAEZE)
    o = services.create_order(adaeze, 50)
    with db.connect() as conn:
        conn.execute("UPDATE Orders SET reserved_until=? WHERE order_id=?",
                     (db.iso(db.now() - timedelta(minutes=1)), o["order_id"]))
    services.run_maintenance(force=True)
    assert services.get_order(o["order_id"])["status"] == "expired"
    assert services.get_listing(50)["status"] == "live"

    order = buy_and_pay(adaeze, 51)
    with db.connect() as conn:
        conn.execute("UPDATE Orders SET paid_at=? WHERE order_id=?",
                     (db.iso(db.now() - timedelta(days=8)), order["order_id"]))
    services.run_maintenance(force=True)
    after = services.get_order(order["order_id"])
    assert after["status"] == "expired"
    assert after["payment"]["status"] == "refunded_simulated"
    assert after["payout"] is None
    assert services.get_listing(51)["status"] == "live"


def test_tc32_refund_reverses_points_and_payout(fresh_db):
    adaeze, okafor = user(ADAEZE), user(OKAFOR)
    order = buy_and_pay(adaeze, 101)
    services.school_admin_drop(order["order_id"], okafor, "Match")
    services.complete_with_code(order["order_id"], order["pickup_code"], okafor)
    bal_t = services.points_balance(TUNDE)
    payments.refund_payment(order["order_id"], None, "Admin test refund", user(ADMIN))
    o = services.get_order(order["order_id"])
    assert o["status"] == "refunded"
    assert o["payment"]["status"] == "refunded_simulated"
    assert o["payout"]["status"] == "payout_simulated_reversed"
    assert services.points_balance(TUNDE) == bal_t - 50
    assert services.get_listing(101)["status"] == "withdrawn"  # the buyer has the copy


def test_much_worse_cancels_at_no_fault_to_buyer(fresh_db):
    adaeze, okafor = user(ADAEZE), user(OKAFOR)
    order = buy_and_pay(adaeze, 101)
    services.school_admin_drop(order["order_id"], okafor, "Much worse")
    o = services.get_order(order["order_id"])
    assert o["status"] == "refunded" and o["payment"]["status"] == "refunded_simulated"


def test_partial_refund_only_by_admin(fresh_db):
    order = buy_and_pay(user(ADAEZE), 101)
    with pytest.raises(services.ServiceError):
        payments.refund_payment(order["order_id"], 500, "partial", user(OKAFOR))
    payments.refund_payment(order["order_id"], 500, "Torn cover found", user(ADMIN))
    assert services.get_order(order["order_id"])["payment"]["status"] == \
        "partially_refunded_simulated"


def test_reconciliation_export(fresh_db):
    order = buy_and_pay(user(ADAEZE), 101)
    rows = payments.reconciliation(order["order_id"])
    assert rows and all(r["mode"] == "simulated" for r in rows)
    assert "reference" in payments.reconciliation_csv(order["order_id"])


def test_voucher_spends_points_on_payment(fresh_db):
    adaeze = user(ADAEZE)
    bal = services.points_balance(ADAEZE)
    assert services.max_vouchers(adaeze, 3400) >= 1
    o = services.create_order(adaeze, 101, vouchers=1)
    assert o["buyer_pays_ngn"] == 3300
    screen = payments.initialize_payment(o["order_id"], adaeze)
    payments.confirm_payment(screen["reference"])
    assert services.points_balance(ADAEZE) == bal - 100


# ---- Girls First (FR-36 to FR-39) --------------------------------------------------

def _windowed_listing():
    with db.connect() as conn:
        return conn.execute("SELECT listing_id FROM Listings WHERE status='live' AND "
                            "girls_first_until > ? AND seller_id NOT IN (1,3) LIMIT 1",
                            (db.now_iso(),)).fetchone()[0]


def test_tc09_girls_first_window(fresh_db):
    lid = _windowed_listing()
    with pytest.raises(services.ServiceError, match="Girls First until"):
        services.create_order(user(MUSA), lid)
    o = services.create_order(user(ADAEZE), lid)
    assert o["status"] == "reserved_unpaid"
    # after the window anyone can reserve
    lid2 = _windowed_listing()
    with db.connect() as conn:
        conn.execute("UPDATE Listings SET girls_first_until=? WHERE listing_id=?",
                     (db.iso(db.now() - timedelta(hours=1)), lid2))
    assert services.create_order(user(MUSA), lid2)["status"] == "reserved_unpaid"


def test_tc17_sponsor_funded_order(fresh_db):
    lid = _windowed_listing()
    adaeze = user(ADAEZE)
    bal = services.sponsor_balance()
    o = services.create_order(adaeze, lid)
    order = services.get_order(o["order_id"])
    assert services.sponsor_eligible(order, adaeze)
    paid = payments.sponsor_fund_order(o["order_id"], adaeze)
    assert paid["status"] == "paid_simulated" and paid["sponsor_funded"] == 1
    assert paid["buyer_pays_ngn"] == 0
    assert services.sponsor_balance() == bal - paid["price_ngn"]
    assert paid["seller_credit_ngn"] == paid["price_ngn"]  # FR-39: settled in full


# ---- Search and location (FR-19, FR-20, FR-57 to FR-62) ----------------------------

def test_tc13_combined_filters(fresh_db):
    f = {"subject": "Mathematics", "state": "Lagos", "max_price": 4000, "band": "Resell"}
    res = services.search_listings(f, 1, None)
    for r in res["results"]:
        assert r["subject"] == "Mathematics" and r["pickup_state"] == "Lagos"
        assert r["asking_price_ngn"] <= 4000 and r["triage"] == "Resell"
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM Listings l JOIN Books b ON b.book_id=l.book_id "
                         "JOIN Schools s ON s.school_id=l.pickup_school_id WHERE "
                         "l.status='live' AND b.subject='Mathematics' AND s.state='Lagos' AND "
                         "l.asking_price_ngn<=4000 AND l.triage='Resell'").fetchone()[0]
    assert res["total"] == n
    gf = services.search_listings({"girls_first_only": True}, 1, None)
    assert gf["total"] >= 15 and all(r["girls_first_active"] for r in gf["results"])


def test_tc14_search_under_one_second(fresh_db):
    t0 = time.time()
    services.search_listings({"q": "mathematics", "sort": "Nearest first"}, 1,
                             services.resolve_buyer_location(user(ADAEZE)))
    assert time.time() - t0 < 1.0


def test_tc34_radius_and_nearest(fresh_db):
    loc = services.resolve_buyer_location(user(ADAEZE))
    res = services.search_listings({"radius_km": 5, "sort": "Nearest first"}, 1, loc)
    assert res["total"] > 0
    assert all(r["distance_km"] <= 5 for r in res["results"])
    d = [r["distance_km"] for r in res["results"]]
    assert d == sorted(d)
    labels = {r["range_label"] for r in services.search_listings(
        {"state": "Lagos", "sort": "Nearest first"}, 1, loc)["results"]}
    labels |= {r["range_label"] for r in services.search_listings(
        {"state": "Lagos", "sort": "Lowest price"}, 2, loc)["results"]}
    assert "Under 2 km" in labels and "2 to 5 km" in labels


def test_tc35_no_location_shows_area(fresh_db):
    res = services.search_listings({}, 1, None)
    r = res["results"][0]
    assert r["distance_km"] is None and r["distance_text"] is None
    assert "," in r["area_label"]


# ---- Recycle (FR-27 to FR-31) -----------------------------------------------------

def test_tc12_nearest_recycler_and_suspension(fresh_db):
    near = services.nearest_recyclers("Lagos-Mainland")
    assert near[0]["business_name"] == "GreenPaper Recyclers Ltd"
    services.suspend(user(ADMIN), "recycler", near[0]["recycler_id"], "test")
    near2 = services.nearest_recyclers("Lagos-Mainland")
    assert all(r["recycler_id"] != near[0]["recycler_id"] for r in near2)


def test_tc10_pool_threshold_schedules_friday(fresh_db):
    tunde = user(TUNDE)
    before = services.pool_status("Lagos-Mainland")
    assert before["kg"] == pytest.approx(19.8) and not before["scheduled"]
    services.add_recycle_item(tunde, 1, book_id=5)
    after = services.pool_status("Lagos-Mainland")
    assert len(after["scheduled"]) == 1
    sched = db.parse(after["scheduled"][0]["scheduled_date"])
    assert sched.weekday() == 4 and sched.hour == 14
    kano = services.pool_status("Kano-City")
    assert kano["items"] > 0 and not kano["scheduled"]  # below threshold, younger than 14 days
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM Notifications WHERE user_id IN (?,?) AND "
                         "event='recycle_scheduled'", (OKAFOR, GREENPAPER)).fetchone()[0]
    assert n == 2


def test_fourteen_day_rule(fresh_db):
    with db.connect() as conn:
        pid = conn.execute("SELECT pickup_id FROM RecyclePickups WHERE cluster_id='Owerri' AND "
                           "status='pooled'").fetchone()[0]
        conn.execute("UPDATE RecycleItems SET created_at=? WHERE pickup_id=?",
                     (db.iso(db.now() - timedelta(days=15)), pid))
    services.check_pools()
    assert services.pool_status("Owerri")["scheduled"]


def test_tc11_weighed_pickup_corrects_impact(fresh_db):
    tunde, green = user(TUNDE), user(GREENPAPER)
    imp0 = services.get_impact()
    services.add_recycle_item(tunde, 1, book_id=5)
    pid = services.pool_status("Lagos-Mainland")["scheduled"][0]["pickup_id"]
    bal0 = services.points_balance(TUNDE)
    with pytest.raises(services.ServiceError):
        services.recycler_weigh(pid, green, 18.7)  # not collected yet
    services.recycler_collect(pid, green)
    services.recycler_weigh(pid, green, 18.7)
    imp = services.get_impact()
    assert imp["kg_recycled_weighed"] == pytest.approx(imp0["kg_recycled_weighed"] + 18.7)
    assert imp["books_recycled"] == imp0["books_recycled"] + 45
    tunde_items = sum(1 for i in services.user_recycle_items(TUNDE)
                      if i["pickup_id"] == pid)
    assert services.points_balance(TUNDE) == bal0 + 20 * tunde_items
    p = services.recycler_record_payment(pid, green)
    assert p["status"] == "paid" and p["paid_ngn"] == round(18.7 * 80)
    with pytest.raises(services.ServiceError):
        services.recycler_weigh(pid, green, 20)  # points never post twice


def test_route_recycle_shape_d2(fresh_db):
    school = services.get_school(1)
    r = services.route_recycle(12, school)
    assert r["est_kg"] == 5.4 and r["quote_ngn"] == 432 and r["rate_per_kg_ngn"] == 80
    assert r["note"] == "Estimate - final amount uses weighed kg at pickup."


def test_recycle_monthly_cap(fresh_db):
    for _ in range(30):
        services.award_points(TUNDE, 20, "recycle", "recycle_item", None)
    with db.connect() as conn:
        month = db.now().strftime("%Y-%m")
        total = conn.execute("SELECT SUM(delta) FROM LoopPoints WHERE user_id=? AND "
                             "reason='recycle' AND substr(created_at,1,7)=?",
                             (TUNDE, month)).fetchone()[0]
    assert total <= config.POINTS_RECYCLE_MONTHLY_CAP


# ---- Points (FR-33, TC-16) ---------------------------------------------------------

def test_tc16_points_ledger_reconciles(fresh_db, png_bytes):
    adaeze = user(ADAEZE)
    o = services.create_order(adaeze, 50)
    services.cancel_order(o["order_id"], adaeze)  # cancelled -> no points
    with db.connect() as conn:
        users = conn.execute("SELECT user_id, loop_points_balance FROM Users").fetchall()
        for uid, cached in users:
            ledger = conn.execute("SELECT COALESCE(SUM(delta),0) FROM LoopPoints WHERE "
                                  "user_id=? AND (expires_at IS NULL OR expires_at > ?)",
                                  (uid, db.now_iso())).fetchone()[0]
            assert cached == ledger
        assert not conn.execute("SELECT 1 FROM LoopPoints WHERE ref_type='order' AND ref_id=?",
                                (o["order_id"],)).fetchone()


def test_leaderboard_uses_initials(fresh_db):
    board = services.leaderboard("Students in my state", "All time", user(ADAEZE))
    assert board["top"]
    for r in board["top"]:
        assert r["name"].endswith(".")


# ---- Audit and forecast --------------------------------------------------------------

def test_audit_log_is_append_only(fresh_db):
    services.log_audit(None, "test", None, None, "x")
    with db.connect() as conn, pytest.raises(db.sqlite3.DatabaseError):
        conn.execute("UPDATE AuditLog SET reason='y'")


def test_forecast_cells(fresh_db):
    fc = services.get_forecast()
    assert len(fc["cells"]) == len(config.STATES) * len(config.SUBJECT_GROUP_ORDER)
    for c in fc["cells"]:
        assert c["label"] in ("High", "Medium", "Low")
        assert len(c["drivers"]) == 2 and c["needed"] >= 0


def test_verification_never_gates(fresh_db, png_bytes):
    u = new_student(email="rej@example.com", school=1)
    services.decide_verification(user(OKAFOR), u["user_id"], False, "Name does not match")
    u = user(u["user_id"])
    assert u["status"] == "badge_rejected"
    lst = publish(u, png_bytes, book_id=60)
    assert lst["status"] == "live"
