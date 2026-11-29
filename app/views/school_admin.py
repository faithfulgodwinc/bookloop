"""Pickup point desk (FR-15, FR-25, FR-42, FR-47), for hosts and helpers.

Scales beyond one teacher per school: a point can be a school or a community hub, have
several helpers, and most handovers are self-service (seller types the buyer's code).
The desk handles drop-offs left at the counter and exceptions.
"""
import streamlit as st

from app import components as ui
from app import config, services

user = ui.require_user("open the pickup point desk", "sa_auth")
if not user:
    st.stop()

points = services.managed_points(user)
if not points:
    if user["role"] in ("school_admin", "platform_admin"):
        st.info("No pickup point is linked to your account yet. Add your school or hub in "
                "Profile, or ask a platform admin to link you.", icon=":material/school:")
        st.stop()
    ui.access_denied()

if len(points) == 1:
    point = points[0]
else:
    names = [f"{p['name']} ({services.point_kind_label(p)})" for p in points]
    pick = st.selectbox("Pickup point", names, key="desk_point")
    point = points[names.index(pick)]

host = services.is_point_host(user, point["school_id"])
st.header(point["name"])
st.caption(f"{services.point_kind_label(point)} - {point['lga']}, {point['state']} - handover at "
           f"{point['pickup_point_label']} - {point['pickup_hours']}"
           + ("" if point["verified"] else " - not yet verified by BookLoop")
           + ("" if host else " - you are a helper here"))

tot = services.school_totals(point["school_id"])
with st.container(horizontal=True, gap="medium"):
    st.metric("Live listings", tot["live_listings"], border=True)
    st.metric("Books handed over", tot["books_sold"], border=True)
    st.metric("Self-service handovers", tot["self_service_handovers"], border=True,
              help="Completed by the seller with the buyer's code, with no desk work needed.")
    st.metric("Pickup point fees earned", f"₦{tot['fees_earned']:,}", border=True,
              help="Simulated. Set by BookLoop admin (0-4% of each sale).")

tab_names = ["Desk", "Recycle pickups"]
if host:
    tab_names += ["Helpers", "Point details"]
    if point.get("kind", "school") == "school":
        tab_names.insert(1, "Badge requests")
tabs = dict(zip(tab_names, st.tabs(tab_names)))

with tabs["Desk"]:
    st.caption("Most handovers are self-service: the seller meets the buyer and types in the "
               "buyer's code. Use the desk when a seller leaves a book here, and for problems.")
    orders = services.school_pickups(point["school_id"])
    if not orders:
        st.caption("Nothing waiting at this pickup point.")
    for o in orders:
        with st.container(border=True):
            st.markdown(f"**{o['title']}** - Order #{o['order_id']} - "
                        f"{services.STATUS_TEXT[o['status']]}")
            st.caption(f"Seller {o['seller_display']} - buyer {o['buyer_display']} - paid "
                       f"{ui.fmt_date(o['paid_at'], True)}")
            if o["status"] == "paid_simulated":
                cond = st.radio("Seller is leaving the book here. Condition compared with the "
                                "listing:", ["Match", "Worse than described", "Much worse"],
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

if "Badge requests" in tabs:
    with tabs["Badge requests"]:
        st.caption("The Verified by school badge raises trust. It never blocks a student from "
                   "listing, buying or recycling.")
        pending = services.pending_verifications(point["school_id"])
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
                    reason = st.text_input("Reason (shown to the student)",
                                           key=f"rr_{p['user_id']}")
                    if st.button("Reject badge", key=f"rj_{p['user_id']}"):
                        try:
                            services.decide_verification(user, p["user_id"], False, reason)
                            st.rerun()
                        except services.ServiceError as exc:
                            st.error(str(exc))

with tabs["Recycle pickups"]:
    pool = services.pool_status(point["cluster_id"])
    st.markdown(f"Cluster **{point['cluster_id']}**: {pool['kg']:.1f} kg of "
                f"{pool['threshold_kg']:.0f} kg pooled ({pool['items']} books).")
    st.progress(min(1.0, pool["kg"] / pool["threshold_kg"]))
    for s in pool["scheduled"]:
        p = services.get_pickup(s["pickup_id"])
        with st.container(border=True):
            st.markdown(f"**Pickup #{p['pickup_id']}** - {p['business_name'] or 'Recycler'} - "
                        f"{p['status']} - {ui.fmt_date(p['scheduled_date'])}, "
                        f"{config.PICKUP_WINDOW} - {p['item_count']} books, about "
                        f"{p['est_kg']:.1f} kg")
            if p["status"] == "scheduled" and host:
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

if "Helpers" in tabs:
    with tabs["Helpers"]:
        st.caption("Add a librarian, prefects or volunteers so the desk never depends on one "
                   "person. Helpers can confirm drop-offs, complete handovers and resolve "
                   "disputes. Only you can approve badges or change helpers.")
        helpers = services.helpers_for(point["school_id"])
        if not helpers:
            st.caption("No helpers yet.")
        for h in helpers:
            with st.container(border=True, horizontal=True, vertical_alignment="center"):
                st.markdown(f"**{h['full_name']}** - {h['email']} - since "
                            f"{ui.fmt_date(h['created_at'])}")
                if st.button("Remove", key=f"rmh_{h['user_id']}"):
                    services.remove_helper(user, point["school_id"], h["user_id"])
                    st.rerun()
        with st.form("add_helper"):
            email = st.text_input("Helper's email (they need a BookLoop account)")
            if st.form_submit_button("Add helper", type="primary"):
                try:
                    h = services.add_helper(user, point["school_id"], email)
                    ui.flash(f"{h['full_name']} is now a helper here.")
                    st.rerun()
                except services.ServiceError as exc:
                    st.error(str(exc))

if "Point details" in tabs:
    with tabs["Point details"]:
        with st.form("point_details"):
            label = st.text_input("Where exactly is the handover?",
                                  value=point["pickup_point_label"] or "")
            hours = st.text_input("Opening hours (include holiday hours if any)",
                                  value=point["pickup_hours"] or "")
            if st.form_submit_button("Save details", type="primary"):
                try:
                    services.update_point_details(user, point["school_id"],
                                                  pickup_point_label=label, pickup_hours=hours)
                    ui.flash("Pickup point details saved.")
                    st.rerun()
                except services.ServiceError as exc:
                    st.error(str(exc))
