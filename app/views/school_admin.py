"""Page 9 - School Admin (FR-15, FR-25, FR-42, FR-47). Sees only their own school."""
import streamlit as st

from app import components as ui
from app import config, services

user = ui.require_user("open School Admin", "sa_auth")
if not user:
    st.stop()
if user["role"] not in ("school_admin", "platform_admin"):
    ui.access_denied()

if user["role"] == "platform_admin":
    schools = services.list_schools()
    if not schools:
        st.info("No schools have joined yet. Testers add their school when they sign up.")
        st.stop()
    name = st.selectbox("School (platform admin view)", [s["name"] for s in schools])
    school = next(s for s in schools if s["name"] == name)
else:
    school = services.get_school(user["school_id"])
    if not school:
        st.info("Your account is not linked to a school yet. A platform admin can link it.")
        st.stop()

st.header(f"School admin - {school['name']}")
tot = services.school_totals(school["school_id"])
with st.container(horizontal=True, gap="medium"):
    st.metric("Live listings", tot["live_listings"], border=True)
    st.metric("Books sold here", tot["books_sold"], border=True)
    st.metric("Students", tot["students"], border=True)
    st.metric("Recycled by students (est.)", f"{tot['kg_contributed']} kg", border=True)

tab_pick, tab_ver, tab_rec = st.tabs(["Today's pickups", "Badge requests", "Recycle pickups"])

with tab_pick:
    orders = services.school_pickups(school["school_id"])
    if not orders:
        st.caption("No handovers waiting at this school.")
    for o in orders:
        with st.container(border=True):
            st.markdown(f"**{o['title']}** - Order #{o['order_id']} - "
                        f"{services.STATUS_TEXT[o['status']]}")
            st.caption(f"Seller {o['seller_display']} - buyer {o['buyer_display']} - paid "
                       f"{ui.fmt_date(o['paid_at'], True)}")
            if o["status"] == "paid_simulated":
                cond = st.radio("Condition compared with the listing",
                                ["Match", "Worse than described", "Much worse"],
                                key=f"cond_{o['order_id']}", horizontal=True)
                if st.button("Confirm drop-off", key=f"drop_{o['order_id']}", type="primary"):
                    try:
                        services.school_admin_drop(o["order_id"], user, cond)
                        ui.flash("Drop-off recorded. Both parties were notified." if cond !=
                                 "Much worse" else "Sale cancelled and the buyer refunded in "
                                 "full (simulated). The listing was re-triaged.")
                        st.rerun()
                    except services.ServiceError as exc:
                        st.error(str(exc))
            elif o["status"] == "dropped_at_school":
                with st.form(f"code_{o['order_id']}", border=False):
                    code = st.text_input("Buyer's 4-digit pickup code", max_chars=4)
                    if st.form_submit_button("Complete handover", type="primary"):
                        try:
                            services.complete_with_code(o["order_id"], code, user)
                            ui.flash("Handover complete. Simulated payout recorded for the "
                                     "seller and points awarded.")
                            st.rerun()
                        except services.ServiceError as exc:
                            st.error(str(exc))
            elif o["status"] == "disputed" and o["dispute"]:
                st.warning(f"Dispute: {o['dispute']['reason']}")
                res = st.selectbox("Resolution", ["Complete anyway", "Refund the buyer",
                                                  "Re-triage to Recycle"],
                                   key=f"res_{o['order_id']}")
                note = st.text_input("Note (required)", key=f"note_{o['order_id']}")
                if st.button("Resolve", key=f"resolve_{o['order_id']}"):
                    try:
                        services.resolve_dispute(o["order_id"], user, res, note)
                        st.rerun()
                    except services.ServiceError as exc:
                        st.error(str(exc))

with tab_ver:
    st.caption("The Verified by school badge raises trust. It never blocks a student from "
               "listing, buying or recycling.")
    pending = services.pending_verifications(school["school_id"])
    if not pending:
        st.caption("No badge requests waiting.")
    for p in pending:
        with st.container(border=True):
            st.markdown(f"**{p['full_name']}** - {p['class_level'] or 'Class not set'} - "
                        f"registered {ui.fmt_date(p['created_at'])}")
            c1, c2 = st.columns([1, 3])
            if c1.button("Approve", key=f"ap_{p['user_id']}", type="primary"):
                services.decide_verification(user, p["user_id"], True)
                st.rerun()
            with c2.popover("Reject"):
                reason = st.text_input("Reason (shown to the student)", key=f"rr_{p['user_id']}")
                if st.button("Reject badge", key=f"rj_{p['user_id']}"):
                    try:
                        services.decide_verification(user, p["user_id"], False, reason)
                        st.rerun()
                    except services.ServiceError as exc:
                        st.error(str(exc))

with tab_rec:
    pool = services.pool_status(school["cluster_id"])
    st.markdown(f"Cluster **{school['cluster_id']}**: {pool['kg']:.1f} kg of "
                f"{pool['threshold_kg']:.0f} kg pooled ({pool['items']} books).")
    st.progress(min(1.0, pool["kg"] / pool["threshold_kg"]))
    for s in pool["scheduled"]:
        p = services.get_pickup(s["pickup_id"])
        with st.container(border=True):
            st.markdown(f"**Pickup #{p['pickup_id']}** - {p['business_name']} - "
                        f"{p['status']} - {ui.fmt_date(p['scheduled_date'])}, "
                        f"{config.PICKUP_WINDOW} - {p['item_count']} books, about "
                        f"{p['est_kg']:.1f} kg")
            if p["status"] == "scheduled":
                c1, c2 = st.columns(2)
                if c1.button("Confirm date", key=f"cd_{p['pickup_id']}",
                             disabled=bool(p["confirmed_by"])):
                    services.confirm_pickup_date(p["pickup_id"], user)
                    st.rerun()
                if not p["alt_date_proposed"]:
                    with c2.popover("Propose another date"):
                        nd = st.date_input("New date", key=f"nd_{p['pickup_id']}")
                        if st.button("Save date", key=f"sd_{p['pickup_id']}"):
                            services.propose_alternative_date(p["pickup_id"], user, nd)
                            st.rerun()
                if p["confirmed_by"]:
                    st.caption(f"Date confirmed by {p['confirmed_by'].replace('_', ' ')}.")
