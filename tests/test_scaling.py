"""Scaling and sustainability: self-service handover, helpers, community hubs, bulk import,
pickup-point fee, bottleneck watch, and in-place migration of an existing database."""
from datetime import timedelta

import pytest

from app import config, db, payments, services
from tests.conftest import BEST, user

ADAEZE, TUNDE, MUSA, OKAFOR, ADMIN = 1, 2, 3, 5, 7


def paid_order(listing_id=101, buyer=ADAEZE):
    b = user(buyer)
    o = services.create_order(b, listing_id, services.resolve_buyer_location(b))
    screen = payments.initialize_payment(o["order_id"], b)
    payments.confirm_payment(screen["reference"])
    return services.get_order(o["order_id"])


def test_migration_is_idempotent_and_upgrades_old_schema(fresh_db):
    with db.connect() as conn:
        db.migrate(conn)
        db.migrate(conn)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(Schools)")}
        order_cols = {r[1] for r in conn.execute("PRAGMA table_info(Orders)")}
        assert "kind" in cols and "handover_mode" in order_cols
        assert conn.execute("SELECT value FROM Settings WHERE key='schema_version'").fetchone()[0] == "2"
        assert conn.execute("SELECT COUNT(*) FROM Orders").fetchone()[0] == 85  # data kept


def test_self_service_handover(fresh_db):
    order = paid_order()
    wrong = "0000" if order["pickup_code"] != "0000" else "1111"
    with pytest.raises(services.ServiceError, match="does not match"):
        services.seller_confirm_handover(order["order_id"], user(TUNDE), wrong)
    with pytest.raises(services.ServiceError, match="do not have access"):
        services.seller_confirm_handover(order["order_id"], user(MUSA), order["pickup_code"])
    pts = services.points_balance(TUNDE)
    done = services.seller_confirm_handover(order["order_id"], user(TUNDE), order["pickup_code"])
    assert done["status"] == "payout_simulated_recorded"
    assert done["handover_mode"] == "self_service"
    assert done["payout"]["amount_ngn"] == 3128
    assert services.points_balance(TUNDE) == pts + 50
    # the buyer can still report a problem afterwards
    services.open_dispute(order["order_id"], user(ADAEZE), "Condition")
    assert services.get_order(order["order_id"])["status"] == "disputed"


def test_helpers_run_the_desk_but_not_badges(fresh_db):
    okafor = user(OKAFOR)
    with pytest.raises(services.ServiceError, match="host"):
        services.add_helper(user(TUNDE), 1, "kemi@demo.bookloop")
    helper = services.add_helper(okafor, 1, "kemi@demo.bookloop")
    kemi = user(helper["user_id"])
    assert [p["school_id"] for p in services.managed_points(kemi)] == [1]
    order = paid_order()
    services.school_admin_drop(order["order_id"], kemi, "Match")
    done = services.complete_with_code(order["order_id"], order["pickup_code"], kemi)
    assert done["status"] == "payout_simulated_recorded" and done["handover_mode"] == "desk"
    with pytest.raises(services.ServiceError, match="do not have access"):
        services.decide_verification(kemi, 10, True)
    with pytest.raises(services.ServiceError):
        services.add_helper(kemi, 1, "zainab@demo.bookloop")  # helpers can't add helpers
    services.remove_helper(okafor, 1, kemi["user_id"])
    assert services.managed_points(user(kemi["user_id"])) == []


def test_community_hub_pickup_point(fresh_db, png_bytes):
    hub = services.add_school(name="Yaba Community Library", state="Lagos",
                              lga="Lagos Mainland", kind="library", created_by=TUNDE,
                              pickup_point_label="Front desk", pickup_hours="Sat 10 am-2 pm")
    assert hub["kind"] == "library" and hub["lat"] is not None
    lst = services.create_listing(user(TUNDE), 9, [png_bytes()], BEST, None, hub["school_id"])
    assert lst["pickup_school"] == "Yaba Community Library"
    assert services.point_kind_label(hub) == "Library"


def test_bulk_import_pickup_points(fresh_db):
    rows = [
        {"name": "Surulere Youth Centre", "state": "Lagos", "lga": "Surulere",
         "kind": "community_centre", "handover_spot": "Reception", "hours": "Daily 9-5"},
        {"name": "Bwari Girls Secondary", "state": "FCT", "lga": "Bwari"},
        {"name": "Surulere Youth Centre", "state": "Lagos", "lga": "Surulere"},  # duplicate
        {"name": "X", "state": "Mars", "lga": ""},                              # invalid
    ]
    with pytest.raises(services.ServiceError):
        services.import_pickup_points(user(TUNDE), rows)
    res = services.import_pickup_points(user(ADMIN), rows)
    assert res["added"] == 2 and res["skipped"] == 1 and len(res["errors"]) == 1
    names = {s["name"]: s for s in services.list_schools()}
    assert names["Surulere Youth Centre"]["verified"] == 1
    assert names["Surulere Youth Centre"]["kind"] == "community_centre"


def test_pickup_point_fee_pays_hosts(fresh_db):
    with pytest.raises(services.ServiceError):
        services.set_school_fee(user(ADMIN), 6)
    services.set_school_fee(user(ADMIN), 4)
    order = paid_order()
    assert order["school_fee_ngn"] == 136 and order["seller_credit_ngn"] == 3400 - 272 - 136
    services.seller_confirm_handover(order["order_id"], user(TUNDE), order["pickup_code"])
    assert services.school_totals(1)["fees_earned"] == 136
    assert services.school_totals(1)["self_service_handovers"] == 1


def test_stalled_handovers_and_seller_reminder(fresh_db):
    order = paid_order()
    with db.connect() as conn:
        conn.execute("UPDATE Orders SET paid_at=? WHERE order_id=?",
                     (db.iso(db.now() - timedelta(days=4)), order["order_id"]))
    stalled = services.stalled_handovers()
    assert stalled and stalled[0]["waiting"] == 1
    services.run_maintenance(force=True)
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM Notifications WHERE user_id=? AND "
                         "event='drop_reminder'", (TUNDE,)).fetchone()[0]
    assert n == 1
    services.run_maintenance(force=True)
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM Notifications WHERE user_id=? AND "
                            "event='drop_reminder'", (TUNDE,)).fetchone()[0] == 1


def test_pilot_reset_clears_helpers(fresh_db):
    services.add_helper(user(OKAFOR), 1, "kemi@demo.bookloop")
    db.reset_demo("pilot")
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM PickupHelpers").fetchone()[0] == 0
    assert config.POINT_KINDS["library"] == "Library"


def test_pickup_code_cannot_be_guessed(fresh_db):
    order = paid_order()
    wrong = "0000" if order["pickup_code"] != "0000" else "1111"
    for _ in range(5):
        with pytest.raises(services.ServiceError, match="does not match"):
            services.seller_confirm_handover(order["order_id"], user(TUNDE), wrong)
    with pytest.raises(services.ServiceError, match="Too many"):
        services.seller_confirm_handover(order["order_id"], user(TUNDE), order["pickup_code"])


def test_refund_before_collection_relists(fresh_db):
    order = paid_order()
    payments.refund_payment(order["order_id"], None, "Never dropped off", user(ADMIN))
    assert services.get_listing(101)["status"] == "live"


def test_vouchers_stay_inside_commission(fresh_db):
    rich = {**user(ADAEZE), "loop_points_balance": 5000}
    for price in (500, 1250, 3400, 6000):
        assert services.max_vouchers(rich, price) * 100 <= price * 0.08


def test_new_recycler_account_is_connected_to_its_pickups(fresh_db):
    r = services.register_user(full_name="Rec One", role="recycler", email="rec@example.com",
                               password="secret1")
    assert services.recycler_pickups(r) == []
    with db.connect() as conn:
        conn.execute("UPDATE Recyclers SET user_id=NULL WHERE recycler_id=1")
    services.save_recycler(user(ADMIN), recycler_id=1, business_name="GreenPaper",
                           contact_name="Rec One", state="Lagos", clusters=["Lagos-Mainland"],
                           rate=80, lat=6.58, lon=3.37, verified=True, note="checked",
                           account_email="rec@example.com")
    services.add_recycle_item(user(TUNDE), 1, book_id=5)
    assert any(x["status"] == "scheduled" for x in services.recycler_pickups(r))
