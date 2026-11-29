"""Simulated checkout (SRS 3.12, FR-49 to FR-53). No card form, no external provider."""
import time

import streamlit as st

from app import components as ui
from app import payments, rules, services

ui.sim_label()
user = ui.require_user("pay for this book", "checkout_auth")
if not user:
    st.stop()

try:
    order_id = int(st.query_params.get("order") or st.session_state.get("last_order") or 0)
except ValueError:
    order_id = 0
order = services.get_order(order_id) if order_id else None
if not order or order["buyer_id"] != user["user_id"]:
    st.info("We could not find that order. Your orders are in My Books.")
    if st.button("Open My Books", type="primary"):
        ui.go("my_books")
    st.stop()
st.session_state.last_order = order_id

st.header("Simulated checkout")

PAID = ("paid_simulated", "dropped_at_school", "collected", "completed",
        "payout_simulated_recorded")


def paid_view(o: dict) -> None:
    st.success("Paid (simulated)" + (" - Paid for by a BookLoop sponsor" if o["sponsor_funded"]
                                      else ""), icon=":material/check_circle:")
    with st.container(border=True):
        st.markdown(f"**Your pickup code: {o['pickup_code']}**")
        st.caption("Show this code to the school admin when you collect the book.")
        st.markdown(f"**{o['title']}** - collect at {o['pickup_school']} "
                    f"({o['pickup_point_label']}), {o['pickup_lga']}, {o['pickup_state']}.")
        saved = o["new_price_ngn"] - o["price_ngn"]
        st.markdown(f"You saved {rules.naira(saved)} "
                    f"({rules.saving_pct(o['new_price_ngn'], o['price_ngn'])}%) against a new copy.")
        if o["payment"]:
            st.caption(f"Simulated reference {o['payment']['reference']}")
    st.caption("Next: the seller drops the book at the school. You will get a notification.")
    if st.button("Open My Books", type="primary"):
        ui.go("my_books")


if order["status"] in PAID:
    paid_view(order)
    st.stop()
if order["status"] not in ("reserved_unpaid", "payment_pending"):
    st.info(f"This order is {services.STATUS_TEXT.get(order['status'], order['status']).lower()}."
            " Choose the book again if it is still available.")
    if st.button("Find a book", type="primary"):
        ui.go("search")
    st.stop()

fail_msg = st.session_state.get(f"fail_{order_id}")
if fail_msg:
    st.warning(fail_msg, icon=":material/info:")
    c1, c2 = st.columns(2)
    if c1.button("Try simulated checkout again", type="primary", width="stretch"):
        st.session_state.pop(f"fail_{order_id}", None)
        st.rerun()
    if c2.button("Choose a different book", width="stretch"):
        st.session_state.pop(f"fail_{order_id}", None)
        services.cancel_order(order_id, user)
        ui.go("search")
    st.stop()

try:
    screen = payments.initialize_payment(order_id, user)
except services.ServiceError as exc:
    st.error(str(exc))
    if st.button("Try again"):
        st.rerun()
    st.stop()

cs = screen["checkout_screen"]
order = services.get_order(order_id)
with st.container(border=True):
    st.markdown(f"**{cs['title']}**")
    st.markdown(f"Total: **{rules.naira(cs['amount_ngn'])}**"
                + (f" (after a {rules.naira(order['voucher_ngn'])} points voucher)"
                   if order["voucher_ngn"] else ""))
    st.markdown(f"Pickup: {cs['pickup_school']}, {order['pickup_lga']}, {order['pickup_state']}"
                + (f" - pickup distance {cs['distance_text']}" if cs["distance_text"] else ""))
    st.caption(f"Simulated reference {screen['reference']}. Your book is held for "
               f"{payments.time_left_text(order)}.")

if services.sponsor_eligible(order, user):
    with st.container(border=True):
        st.markdown("**Girls First sponsor funding is available for this book.**")
        st.caption("A BookLoop sponsor can pay the seller in full, so you pay ₦0. "
                   "Simulated - prototype only.")
        if st.button("Use sponsor funding (₦0 to you)", icon=":material/volunteer_activism:"):
            try:
                payments.sponsor_fund_order(order_id, user)
                st.rerun()
            except services.ServiceError as exc:
                st.error(str(exc))

c1, c2, c3 = st.columns(3)
if c1.button("Pay (simulated)", type="primary", width="stretch"):
    with st.spinner("We are recording your simulated payment. This usually takes a few "
                    "seconds. Keep this page open, or check My Books."):
        time.sleep(0.6)
        try:
            payments.confirm_payment(screen["reference"], actor_id=user["user_id"])
        except services.ServiceError as exc:
            st.session_state[f"fail_{order_id}"] = str(exc)
    st.rerun()
if c2.button("Simulate a failed payment", width="stretch"):
    try:
        st.session_state[f"fail_{order_id}"] = payments.fail_simulated(
            screen["reference"], user["user_id"])
    except services.ServiceError as exc:
        st.session_state[f"fail_{order_id}"] = str(exc)
    st.session_state[f"failed_once_{order_id}"] = True
    st.rerun()
if c3.button("Cancel", width="stretch"):
    try:
        st.session_state[f"fail_{order_id}"] = payments.fail_simulated(
            screen["reference"], user["user_id"], why="cancelled_by_buyer")
    except services.ServiceError as exc:
        st.session_state[f"fail_{order_id}"] = str(exc)
    st.rerun()

st.caption("Choosing Pay (simulated) records a simulated payment inside BookLoop. No card, bank "
           "or PIN details are ever asked for.")
if st.button("Choose a different book", type="tertiary"):
    services.cancel_order(order_id, user)
    ui.go("search")
