"""Page 5 - My Books / Orders (Section 7.2): Selling, Buying, Recycling, Points history."""
import json

import streamlit as st

from app import components as ui
from app import config, db, rules, services

user = ui.require_user("open My Books", "mybooks_auth")
if not user:
    st.stop()

st.header("My books")
tab_sell, tab_buy, tab_rec, tab_pts, tab_wish = st.tabs(
    ["Selling", "Buying", "Recycling", "Points history", "Wishlist"])


def order_card(o: dict, viewer: str) -> None:
    with st.container(border=True):
        st.markdown(f"**{o['title']}** - Order #{o['order_id']}")
        ui.timeline(o)
        st.markdown(services.next_action_text(o, user["user_id"]))
        cols = st.columns(3)
        cols[0].caption(f"Price {rules.naira(o['price_ngn'])}"
                        + (" - Paid for by a BookLoop sponsor" if o["sponsor_funded"] else ""))
        cols[1].caption(f"Pickup: {o['pickup_school']} ({o['pickup_point_label']})"
                        + (f" - {o['distance_text']}" if o["distance_text"] else ""))
        cols[2].caption(f"Created {ui.fmt_date(o['created_at'])}")
        if o["payment"]:
            p = o["payment"]
            st.caption(f"Simulated payment {p['reference']} - {p['status'].replace('_', ' ')} - "
                       f"{rules.naira(p['amount_kobo'] // 100)}. {config.SIM_LABEL}")
        if viewer == "buyer" and o["status"] in ("paid_simulated", "dropped_at_school"):
            st.markdown(f"Pickup code: **{o['pickup_code']}**")
            st.caption("Show this code to the seller when you meet at the pickup point, or to "
                       "the desk helper if the seller left the book there.")
        if viewer == "seller" and o["status"] in ("paid_simulated", "dropped_at_school"):
            with st.form(f"handover_{o['order_id']}", border=True):
                st.markdown("**Hand over in person**")
                st.caption(f"Meet the buyer at {o['pickup_school']} ({o['pickup_point_label']}, "
                           f"{o['pickup_hours']}). Ask for their 4-digit code and type it here.")
                code = st.text_input("Buyer's pickup code", max_chars=4,
                                     key=f"hc_{o['order_id']}")
                if st.form_submit_button("Complete handover", type="primary"):
                    try:
                        services.seller_confirm_handover(o["order_id"], user, code)
                        ui.flash("Handover complete. Your simulated payout is recorded and you "
                                 "earned 50 points.")
                        st.rerun()
                    except services.ServiceError as exc:
                        st.error(str(exc))
        if viewer == "seller":
            if o["payout"]:
                po = o["payout"]
                st.markdown(f"Simulated payout: **{rules.naira(po['amount_ngn'])}** - "
                            f"{po['status'].replace('_', ' ')}")
                st.caption(config.SIM_PAYOUT_LABEL)
            elif o["status"] not in ("cancelled", "expired", "refunded"):
                st.caption(f"You will receive {rules.naira(o['seller_credit_ngn'])} (price minus "
                           f"{rules.naira(o['commission_ngn'])} commission) as a simulated payout "
                           "when the handover completes.")
        actions = st.container(horizontal=True)
        unpaid = o["status"] in ("reserved_unpaid", "payment_pending")
        if viewer == "buyer" and unpaid and db.parse(o["reserved_until"]) > db.now():
            if actions.button("Pay now (simulated)", key=f"pay_{o['order_id']}", type="primary"):
                ui.go("checkout", order=o["order_id"])
            if actions.button("Cancel order", key=f"cancel_{o['order_id']}"):
                services.cancel_order(o["order_id"], user)
                st.rerun()
        done = o["status"] in ("completed", "payout_simulated_recorded")
        rated = o["rated_by_buyer"] if viewer == "buyer" else o["rated_by_seller"]
        if done and not rated:
            with actions.popover("Rate the " + ("seller" if viewer == "buyer" else "buyer"),
                                 icon=":material/star:"):
                stars = st.feedback("stars", key=f"stars_{o['order_id']}")
                tag = st.selectbox("Tag (optional)", ["", "As described", "On time",
                                                      "Late drop-off", "Friendly"],
                                   key=f"tag_{o['order_id']}")
                if st.button("Send rating", key=f"rate_{o['order_id']}", disabled=stars is None):
                    services.rate_order(o["order_id"], user, stars + 1, tag or None)
                    st.rerun()
        can_dispute = o["status"] in ("dropped_at_school", "collected", "completed",
                                      "payout_simulated_recorded") and not o["dispute"]
        if can_dispute:
            with actions.popover("Report a problem", icon=":material/report:"):
                reason = st.selectbox("Reason", ["Condition", "Wrong book", "No-show", "Other"],
                                      key=f"dr_{o['order_id']}")
                if st.button("Open dispute", key=f"dispute_{o['order_id']}"):
                    try:
                        services.open_dispute(o["order_id"], user, reason)
                        st.rerun()
                    except services.ServiceError as exc:
                        st.error(str(exc))
        if o["dispute"]:
            st.caption(f"Dispute: {o['dispute']['reason']} - {o['dispute']['status']}"
                       + (f" ({o['dispute']['resolution']})" if o["dispute"]["resolution"]
                          else ""))


with tab_sell:
    listings = services.seller_listings(user["user_id"])
    sales = services.orders_for(user["user_id"], "seller")
    if not listings:
        st.info("You have not listed a book yet. Your finished-class books could pay for next "
                "term's books.")
        if st.button("Sell a book", type="primary", key="empty_sell"):
            ui.go("sell")
    else:
        payout_total = sum((o["payout"] or {}).get("amount_ngn", 0) for o in sales
                           if o["payout"] and o["payout"]["status"] == "payout_simulated_recorded")
        st.metric("Simulated payouts recorded", rules.naira(payout_total))
        st.caption(config.SIM_PAYOUT_LABEL)
        active = [o for o in sales if o["status"] not in ("payout_simulated_recorded",
                                                           "cancelled", "expired", "refunded")]
        if active:
            st.subheader("Orders in progress")
            for o in active:
                order_card(o, "seller")
        st.subheader("My listings")
        for lst in listings:
            if lst["status"] == "recycle_routed":
                continue
            with st.container(border=True):
                c1, c2 = st.columns([3, 2])
                c1.markdown(f"**{lst['title']}** - {rules.naira(lst['asking_price_ngn'])}")
                c1.caption(f"{lst['status'].replace('_', ' ').capitalize()} - Score "
                           f"{lst['health_score']} - listed {ui.fmt_date(lst['created_at'])}"
                           f" - expires {ui.fmt_date(lst['expires_at'])}")
                row = c2.container(horizontal=True)
                lid = lst["listing_id"]
                if lst["status"] == "live" and row.button("Pause", key=f"pause_{lid}"):
                    services.set_listing_status(user, lid, "pause")
                    st.rerun()
                if lst["status"] == "paused" and row.button("Resume", key=f"resume_{lid}"):
                    services.set_listing_status(user, lid, "resume")
                    st.rerun()
                if lst["status"] in ("live", "paused", "expired"):
                    if row.button("Withdraw", key=f"wd_{lid}"):
                        try:
                            services.set_listing_status(user, lid, "withdraw")
                            st.rerun()
                        except services.ServiceError as exc:
                            st.error(str(exc))
                    if row.button("Recycle this book", key=f"rc_{lid}"):
                        services.add_recycle_item(user, lst["pickup_school_id"],
                                                  book_id=lst["book_id"], listing_id=lid)
                        ui.flash("Sent to your school recycle pool.")
                        st.rerun()
                if lst["status"] in ("live", "expired") and not lst["renewed"]:
                    if row.button("Renew 60 days", key=f"renew_{lid}"):
                        services.set_listing_status(user, lid, "renew")
                        st.rerun()
                if lst["status"] in ("live", "paused") and lst["triage"] != config.TRIAGE_RECYCLE \
                        and not lst["is_donation"]:
                    with row.popover("Edit price"):
                        lo, hi = rules.price_band(lst["new_price_ngn"], lst["triage"])
                        np_ = st.number_input("New price", min_value=0, step=50,
                                              value=int(lst["asking_price_ngn"]), key=f"np_{lid}")
                        st.caption(f"Allowed {rules.naira(lo)} to {rules.naira(hi)}")
                        if st.button("Save price", key=f"sp_{lid}"):
                            try:
                                services.edit_listing_price(user, lid, int(np_))
                                st.rerun()
                            except services.ServiceError as exc:
                                st.error(str(exc))
        past = [o for o in sales if o not in active]
        if past:
            with st.expander(f"Past sales ({len(past)})"):
                for o in past:
                    order_card(o, "seller")

with tab_buy:
    buys = services.orders_for(user["user_id"], "buyer")
    if not buys:
        st.info("You have not bought a book yet. Find your class books at 50-70% off.")
        if st.button("Find a book", type="primary", key="empty_buy"):
            ui.go("search")
    for o in buys:
        order_card(o, "buyer")

with tab_rec:
    items = services.user_recycle_items(user["user_id"])
    if not items:
        st.info("No books waiting in this cluster yet. Yours could start the next pickup.")
    else:
        kg = sum(i["est_kg"] for i in items)
        st.metric("Books you sent to recycling", len(items), help=f"About {kg:.1f} kg estimated")
        st.dataframe([{"Book": i["title"] or "Book", "Cluster": i["cluster_id"],
                       "Status": i["pickup_status"], "Added": ui.fmt_date(i["created_at"]),
                       "Points": str(i["points_awarded"]) if i["points_awarded"] else "When weighed"} for i in items],
                     hide_index=True)
    if st.button("Recycle a book", key="mb_recycle"):
        ui.go("recycle")

with tab_pts:
    bal = services.points_balance(user["user_id"])
    st.metric("Loop Points balance", bal)
    hist = services.points_history(user["user_id"])
    reasons = {"sale_complete": "Book sold", "buy_complete": "Used book bought",
               "donate": "Book donated", "recycle": "Book recycled",
               "first_listing": "First listing bonus", "voucher_spend": "Voucher used",
               "expiry": "Expired", "reversal": "Reversed (refund)", "fee_waiver": "Fee waiver"}
    st.dataframe([{"Date": ui.fmt_date(h["created_at"]), "Points": h["delta"],
                   "Why": reasons.get(h["reason"], h["reason"])} for h in hist], hide_index=True)
    ui.points_footer()

with tab_wish:
    wishes = services.wishlist_for(user["user_id"])
    if not wishes:
        st.caption("Save a book or a search alert and we will notify you about price drops and "
                   "new copies in your state.")
    for w in wishes:
        with st.container(border=True, horizontal=True, vertical_alignment="center"):
            label = w["title"] or "Search alert: " + ", ".join(
                f"{v}" for k, v in json.loads(w["filters_json"] or "{}").items()
                if v and k not in ("sort",))
            st.markdown(label)
            if st.button("Remove", key=f"wrm_{w['wish_id']}"):
                services.remove_wishlist(user["user_id"], w["wish_id"])
                st.rerun()
