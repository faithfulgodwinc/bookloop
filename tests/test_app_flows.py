"""Headless UI flow tests with Streamlit AppTest (TC-36, TC-37, TC-38, Flow B).

These click through the real pages: guest browse, Buy -> sign-in prompt -> back on the same
book -> confirm -> simulated checkout -> Paid (simulated).
"""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import components, db, services

APP = str(Path(__file__).resolve().parent.parent / "app.py")
PAGES = ["home", "search", "sell", "recycle", "impact", "leaderboard"]


def new_app():
    components._LOC_STATE.clear()
    return AppTest.from_file(APP, default_timeout=60)


def click(at, label):
    for b in at.button:
        if b.label == label:
            b.click()
            return at.run()
    raise AssertionError(f"button {label!r} not found: {[b.label for b in at.button]}")


def texts(at):
    out = [m.value for m in at.markdown] + [c.value for c in at.caption]
    out += [e.value for e in at.error] + [s.value for s in at.success] + [i.value for i in at.info]
    out += [w.value for w in at.warning]
    return "\n".join(str(t) for t in out)


@pytest.mark.parametrize("page", PAGES)
def test_tc36_guest_pages_open_without_prompt(fresh_db, page):
    at = new_app()
    at.switch_page(f"app/views/{page}.py")
    at.run()
    assert not at.exception
    assert not [e for e in at.error]
    assert "Sign in or create a free account" not in texts(at)


def test_tc37_guest_buy_signs_in_and_pays(fresh_db):
    at = new_app()
    at.session_state["last_listing"] = 101
    at.switch_page("app/views/book_detail.py")
    at.run()
    assert "Sign in or create a free account" not in texts(at)
    click(at, "Buy this book")
    assert "Sign in or create a free account to buy this book" in texts(at)
    click(at, "Adaeze - Buyer")                       # one-tap demo account
    assert at.session_state["user_id"] == 1
    assert "Confirm before you pay" in texts(at)      # back on the same book, ready to confirm
    at.checkbox[0].check().run()
    at = click(at, "Reserve and go to simulated checkout")
    assert not at.exception
    with db.connect() as conn:
        order_id = conn.execute("SELECT MAX(order_id) FROM Orders").fetchone()[0]
    assert services.get_order(order_id)["status"] in ("reserved_unpaid", "payment_pending")


def test_checkout_page_pays(fresh_db):
    order = services.create_order(services.get_user(1), 101)
    at = new_app()
    at.session_state["user_id"] = 1
    at.session_state["last_order"] = order["order_id"]
    at.switch_page("app/views/checkout.py")
    at.run()
    assert "Simulated checkout - prototype only" in texts(at)
    click(at, "Simulate a failed payment")
    assert "did not go through" in texts(at)
    click(at, "Try simulated checkout again")
    click(at, "Pay (simulated)")
    assert services.get_order(order["order_id"])["status"] == "paid_simulated"
    assert "Your pickup code" in texts(at)


def test_tc38_sell_draft_survives_sign_in(fresh_db, png_bytes):
    at = new_app()
    at.switch_page("app/views/sell.py")
    at.run()
    at.text_input(key="sell_q").input("Modern Biology").run()
    pick = next(b for b in at.button if b.label.startswith("Modern Biology"))
    pick.click().run()
    # photo upload cannot be simulated through AppTest; seed the draft as the uploader would
    data, h = services.compress_photo(png_bytes())
    at.session_state["sell_draft"]["photos"]["cover"] = {"name": "c.png", "data": data,
                                                         "hash": h}
    at.run()
    click(at, "Next")
    for key in ("q_cover", "q_spine", "q_missing_pages", "q_writing", "q_water", "q_readable"):
        at.radio(key=f"q_{key}").set_value(at.radio(key=f"q_{key}").options[0]).run()
    click(at, "See my score and price")
    at.selectbox(key="sell_school").set_value("Demo Secondary School, Ikeja").run()
    at.checkbox(key="sell_confirm").check().run()
    click(at, "Publish")
    assert "Sign in or create a free account to sell a book" in texts(at)
    click(at, "Tunde - Seller")
    assert "Your book is live" in texts(at)
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM Listings WHERE seller_id=2 AND status='live' "
                         "AND photo_hash=?", (h,)).fetchone()[0]
    assert n == 1


def test_tc20_student_blocked_from_admin_url(fresh_db):
    at = new_app()
    at.session_state["user_id"] = 1
    at.switch_page("app/views/admin.py")
    at.run()
    assert "You do not have access to this page." in texts(at)
