"""Pilot mode: real testing starts empty; testers add schools and real books."""
import shutil

import pytest

from app import config, db, payments, services
from tests.conftest import BEST


@pytest.fixture()
def pilot_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "pilot.db")
    monkeypatch.setattr(config, "UPLOADS_DIR", tmp_path / "uploads")
    db.init_db(force=True, mode="pilot")
    services.invalidate_caches()
    yield
    services.invalidate_caches()


def test_pilot_starts_clean(pilot_db):
    assert db.data_mode() == "pilot"
    with db.connect() as conn:
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("Books", "Schools", "Recyclers", "Listings", "Orders", "LoopPoints")}
        demo = conn.execute("SELECT COUNT(*) FROM Users WHERE is_demo=1").fetchone()[0]
        others = conn.execute("SELECT COUNT(*) FROM Users WHERE is_demo=0").fetchone()[0]
    assert counts == {"Books": 200, "Schools": 0, "Recyclers": 0, "Listings": 0, "Orders": 0,
                      "LoopPoints": 0}
    assert demo == 6 and others == 0
    imp = services.get_impact()
    assert imp["books_recirculated"] == 0 and imp["naira_saved"] == 0
    assert services.login("adaeze@demo.bookloop", "demo1234")[0]


def test_tester_adds_school_lists_and_sells(pilot_db, png_bytes):
    seller = services.register_user(
        full_name="Ngozi Test", role="student", email="ngozi@example.com", password="secret1",
        class_level="SSS 3", gender="female",
        new_school={"name": "Community Grammar School", "state": "Lagos", "lga": "Surulere"})
    school = services.get_school(seller["school_id"])
    assert school["verified"] == 0 and school["lat"] is not None
    assert any(q["kind"] == "school_verification" for q in services.admin_queue())
    lst = services.create_listing(seller, 1, [png_bytes()], BEST, None, school["school_id"])
    assert lst["status"] == "live" and lst["pickup_verified"] == 0

    buyer = services.register_user(full_name="Emeka Test", role="student",
                                   email="emeka@example.com", password="secret1",
                                   school_id=school["school_id"], gender="male")
    loc = services.resolve_buyer_location(buyer)
    res = services.search_listings({}, 1, loc)
    assert res["total"] == 1 and res["results"][0]["distance_text"] == "Same school area"
    order = services.create_order(buyer, lst["listing_id"], loc)
    screen = payments.initialize_payment(order["order_id"], buyer)
    payments.confirm_payment(screen["reference"])
    # a teacher signs up as School Admin for the same school and runs the handover
    teacher = services.register_user(full_name="Mrs Bello", role="school_admin",
                                     email="bello@example.com", password="secret1",
                                     school_id=school["school_id"])
    with pytest.raises(services.ServiceError):   # a self-declared role grants nothing
        services.school_admin_drop(order["order_id"], teacher, "Match")
    assert any(q["kind"] == "host_request" for q in services.admin_queue())
    services.link_user_school(services.get_user(7), teacher["user_id"], school["school_id"], True)
    assert services.login("admin@demo.bookloop", "demo1234")[0] is None
    services.school_admin_drop(order["order_id"], teacher, "Match")
    code = services.get_order(order["order_id"])["pickup_code"]
    services.complete_with_code(order["order_id"], code, teacher)
    imp = services.get_impact()
    assert imp["books_recirculated"] == 1 and imp["active_schools"] == 1


def test_recycle_without_recycler_waits_in_pool(pilot_db):
    u = services.register_user(
        full_name="Recycle Test", role="student", email="r@example.com", password="secret1",
        new_school={"name": "Owerri Girls School", "state": "Imo", "lga": "Owerri North"})
    res = services.add_recycle_item(u, u["school_id"], book_id=5)
    assert res["pool"]["items"] == 1 and not res["pool"]["scheduled"]


def test_switch_back_to_demo(pilot_db):
    db.reset_demo("demo")
    assert db.data_mode() == "demo"
    assert services.get_impact()["books_recirculated"] == 85
