"""Page 10 - Admin / Sponsor / Recycler Pickups (role-dependent, FR-32, FR-39, FR-45 to
FR-48). Direct URL access by any other role shows the access message (NFR-12)."""
import json

import pandas as pd
import streamlit as st

from app import components as ui
from app import config, db, ml, payments, rules, services

user = ui.require_user("open this page", "admin_auth")
if not user:
    st.stop()
role = user["role"]
if role not in ("platform_admin", "sponsor", "recycler"):
    ui.access_denied()


# ======================================================================================
def recycler_pickups(actor: dict) -> None:
    st.header("Pickups")
    pickups = services.recycler_pickups(actor)
    if not pickups:
        st.caption("No pickups scheduled for you yet. You will get a notification when a school "
                   "cluster pool reaches 20 kg or 14 days.")
    for p in pickups:
        with st.container(border=True):
            st.markdown(f"**Pickup #{p['pickup_id']} - {p['cluster_id']}** - {p['status']}")
            st.caption(f"{ui.fmt_date(p['scheduled_date'])}, {config.PICKUP_WINDOW} - "
                       f"{p['item_count']} books - estimate {p['est_kg']:.1f} kg - "
                       f"{rules.naira(p['rate_per_kg_ngn'])}/kg")
            pid = p["pickup_id"]
            try:
                if p["status"] == "scheduled":
                    c1, c2, c3 = st.columns(3)
                    if c1.button("Confirm date", key=f"rcd_{pid}", disabled=bool(p["confirmed_by"])):
                        services.confirm_pickup_date(pid, actor)
                        st.rerun()
                    if not p["alt_date_proposed"]:
                        with c2.popover("Propose another date"):
                            nd = st.date_input("New date", key=f"rnd_{pid}")
                            if st.button("Save date", key=f"rsd_{pid}"):
                                services.propose_alternative_date(pid, actor, nd)
                                st.rerun()
                    if c3.button("Confirm collection", key=f"col_{pid}", type="primary"):
                        services.recycler_collect(pid, actor)
                        st.rerun()
                elif p["status"] == "collected":
                    kg = st.number_input("Weighed kg", min_value=0.0, step=0.1,
                                         value=float(p["est_kg"]), key=f"kg_{pid}")
                    if st.button("Save weighed kg", key=f"w_{pid}", type="primary"):
                        services.recycler_weigh(pid, actor, kg)
                        st.rerun()
                elif p["status"] == "weighed":
                    amount = p["actual_kg"] * p["rate_per_kg_ngn"]
                    st.markdown(f"Weighed {p['actual_kg']:.1f} kg - payment due "
                                f"{rules.naira(amount)} to the school cluster.")
                    ui.sim_label()
                    if st.button("Record simulated payment", key=f"pay_{pid}", type="primary"):
                        services.recycler_record_payment(pid, actor)
                        st.rerun()
                elif p["status"] == "paid":
                    st.caption(f"Paid (simulated) {rules.naira(p['paid_ngn'])} - "
                               f"{p['payment_reference']}")
            except services.ServiceError as exc:
                st.error(str(exc))


# ======================================================================================
def sponsor_page(actor: dict) -> None:
    st.header("Sponsor dashboard")
    dash = services.sponsor_dashboard(actor["user_id"])
    imp = services.get_impact()
    with st.container(horizontal=True, gap="medium"):
        st.metric("Fund balance", rules.naira(dash["balance"]), border=True)
        st.metric("Books funded", dash["books_funded"], border=True)
        st.metric("Girls First reservations (all)", imp["girls_first_reservations"], border=True)
    st.caption("Sponsor money is pass-through - it is never counted as BookLoop revenue. "
               "No student contact details are shown here.")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Spend by state**")
        if dash["spend_by_state"]:
            st.bar_chart(pd.DataFrame({"state": list(dash["spend_by_state"]),
                                       "naira": list(dash["spend_by_state"].values())}),
                         x="state", y="naira", color="#166534", height=220)
    with c2:
        st.markdown("**Spend by subject**")
        if dash["spend_by_subject"]:
            st.bar_chart(pd.DataFrame({"subject": list(dash["spend_by_subject"]),
                                       "naira": list(dash["spend_by_subject"].values())}),
                         x="subject", y="naira", color="#166534", height=220)

    st.subheader("Fund a Girls First copy", divider="green")
    with db.connect() as conn:
        ids = [r[0] for r in conn.execute(
            "SELECT order_id FROM Orders WHERE girls_first_reservation=1 AND sponsor_funded=0 AND "
            "status IN ('reserved_unpaid','payment_pending')")]
    waiting = [services.get_order(i) for i in ids]
    if not waiting:
        st.caption("No Girls First reservations are waiting for payment right now.")
    for o in waiting:
        with st.container(border=True, horizontal=True, vertical_alignment="center"):
            st.markdown(f"**{o['title']}** - {o['subject']} - {o['pickup_state']} - "
                        f"{rules.naira(o['price_ngn'])}")
            if st.button("Fund this copy", key=f"fund_{o['order_id']}", type="primary"):
                try:
                    payments.sponsor_fund_order(o["order_id"], actor)
                    st.rerun()
                except services.ServiceError as exc:
                    st.error(str(exc))

    st.subheader("Add to the fund", divider="green")
    ui.sim_label()
    amount = st.number_input("Amount (₦)", min_value=1000, step=1000, value=10000)
    if st.button("Pay (simulated)"):
        ref = payments.sponsor_topup(actor, int(amount))
        ui.flash(f"Fund topped up (simulated). Reference {ref}.")
        st.rerun()
    st.markdown("**Fund ledger**")
    st.dataframe([{"Date": ui.fmt_date(r["created_at"]), "Amount": rules.naira(r["delta_ngn"]),
                   "Reason": r["reason"], "Reference": r["payment_reference"] or ""}
                  for r in dash["ledger"]], hide_index=True)


# ======================================================================================
def admin_page(actor: dict) -> None:
    st.header("Platform admin")
    if not all(ml.models_status().values()):
        missing = [k for k, v in ml.models_status().items() if not v]
        st.warning("Models not found - running on rules. Run the notebook to train. "
                   f"(missing: {', '.join(missing)})", icon=":material/model_training:")
    ov = services.admin_overview()
    tabs = st.tabs(["Overview", "Queue", "Users", "Listings", "Recyclers", "Schools",
                    "Catalogue", "Payments", "Recycle pickups", "Settings", "Audit log",
                    "Backup and reset"])

    with tabs[0]:
        import os
        mounted = os.path.ismount(config.STORAGE_DIR)
        st.markdown(f"**Data storage:** `{config.STORAGE_DIR}` - "
                    + ("persistent volume mounted" if mounted
                       else "not a mounted volume (data resets on redeploy)")
                    + f" - {db.data_mode()} data created {ui.fmt_date(db.data_since(), True)} WAT")
        c1, c2, c3 = st.columns(3)
        c1.markdown("**Users by status**")
        c1.table(ov["users_by_status"])
        c2.markdown("**Listings by triage band**")
        c2.table(ov["listings_by_triage"])
        c3.markdown("**Orders by state**")
        c3.table(ov["orders_by_state"])
        st.markdown("**Recycle pools by cluster**")
        st.dataframe(ov["pools"], hide_index=True)
        st.metric("Sponsor fund balance", rules.naira(services.sponsor_balance()))
        st.markdown(f"**Stalled handovers** (paid, not handed over after "
                    f"{config.STALLED_HANDOVER_DAYS} days)")
        stalled = services.stalled_handovers()
        if stalled:
            st.dataframe([{"Pickup point": r["pickup_point"],
                           "Type": config.POINT_KINDS.get(r["kind"] or "school", "School"),
                           "State": r["state"], "Waiting": r["waiting"],
                           "Oldest payment": ui.fmt_date(r["oldest_paid"])} for r in stalled],
                         hide_index=True)
            st.caption("Bottleneck signal: add helpers at these points or a community hub "
                       "nearby. Sellers get an automatic reminder after 2 days.")
        else:
            st.caption("No stalled handovers.")
        st.markdown("**Dispute queue**")
        if ov["disputes"]:
            st.dataframe(ov["disputes"], hide_index=True)
            st.caption("Resolve disputes on the School Admin page (choose the school).")
        else:
            st.caption("No open disputes.")

    with tabs[1]:
        q = services.admin_queue()
        if not q:
            st.caption("Nothing waiting.")
        for item in q:
            with st.container(border=True, horizontal=True, vertical_alignment="center"):
                st.markdown(f"**{item['kind'].replace('_', ' ').capitalize()}** - "
                            f"{item['ref_type']} {item['ref_id'] or ''}: {item['detail']}")
                if st.button("Mark resolved", key=f"q_{item['item_id']}"):
                    services.resolve_queue_item(item["item_id"], actor)
                    st.rerun()

    with tabs[2]:
        shared = bool(actor.get("is_demo"))
        st.dataframe([{**u, "email": "hidden" if shared and not str(u["email"]).endswith(
            "@demo.bookloop") else u["email"]} for u in services.list_users()], hide_index=True)
        with st.form("suspend_user"):
            uid = st.number_input("User ID", min_value=1, step=1)
            reason = st.text_input("Reason (kept in the audit log)")
            undo = st.checkbox("Lift suspension instead")
            if st.form_submit_button("Apply"):
                try:
                    services.suspend(actor, "user", int(uid), reason, undo)
                    st.success("Saved.")
                except services.ServiceError as exc:
                    st.error(str(exc))
        st.markdown("**Link a user to a school** (for example a teacher who runs a pickup "
                    "point)")
        schools_all = services.list_schools()
        with st.form("link_school"):
            luid = st.number_input("User ID", min_value=1, step=1, key="link_uid")
            sname = st.selectbox("School", [s["name"] for s in schools_all], index=None)
            mk = st.checkbox("Make them this school's School Admin")
            if st.form_submit_button("Link"):
                sid = next((s["school_id"] for s in schools_all if s["name"] == sname), None)
                try:
                    services.link_user_school(actor, int(luid), sid, mk)
                    st.success("Linked.")
                except services.ServiceError as exc:
                    st.error(str(exc))

    with tabs[3]:
        with st.form("suspend_listing"):
            lid = st.number_input("Listing ID", min_value=1, step=1)
            reason = st.text_input("Reason (kept in the audit log)")
            undo = st.checkbox("Restore instead")
            if st.form_submit_button("Apply"):
                try:
                    services.suspend(actor, "listing", int(lid), reason, undo)
                    st.success("Saved.")
                except services.ServiceError as exc:
                    st.error(str(exc))

    with tabs[4]:
        recs = services.list_recyclers()
        st.dataframe([{"ID": r["recycler_id"], "Business": r["business_name"],
                       "Contact": r["contact_name"], "State": r["state"],
                       "Clusters": ", ".join(json.loads(r["clusters_served"] or "[]")),
                       "Contributor rate /kg": r["rate_per_kg_ngn"],
                       "Gross rate /kg (10% coordination fee)": r["gross_rate_per_kg_ngn"],
                       "Verified": bool(r["verified"]), "Suspended": bool(r["suspended"])}
                      for r in recs], hide_index=True)
        clusters = services.filter_options()["clusters"]
        options = ["New recycler"] + [f"{r['recycler_id']} - {r['business_name']}" for r in recs]
        pick = st.selectbox("Edit", options)
        r = recs[options.index(pick) - 1] if pick != "New recycler" else {}
        with st.form("recycler_form"):
            name = st.text_input("Business name", value=r.get("business_name", ""))
            contact = st.text_input("Contact person", value=r.get("contact_name") or "")
            state = st.selectbox("State", config.STATES, index=config.STATES.index(
                r["state"]) if r.get("state") in config.STATES else 0)
            cl = st.multiselect("Clusters served", clusters,
                                default=json.loads(r.get("clusters_served") or "[]"))
            rate = st.number_input("Rate per kg (₦)", min_value=1, step=1,
                                   value=int(r.get("rate_per_kg_ngn") or 80))
            lat = st.number_input("Latitude", value=float(r.get("lat") or 6.5), format="%.4f")
            lon = st.number_input("Longitude", value=float(r.get("lon") or 3.4), format="%.4f")
            ver = st.checkbox("Verified", value=bool(r.get("verified")))
            note = st.text_input("Verification note", value=r.get("verification_note") or "")
            mail = st.text_input("Recycler's BookLoop account email (connects their pickups)")
            if st.form_submit_button("Save recycler"):
                try:
                    services.save_recycler(actor, recycler_id=r.get("recycler_id"),
                                           business_name=name, contact_name=contact, state=state,
                                           clusters=cl, rate=rate, lat=lat, lon=lon,
                                           verified=ver, note=note, account_email=mail)
                    st.rerun()
                except services.ServiceError as exc:
                    st.error(str(exc))
        if r:
            c1, c2 = st.columns(2)
            reason = c1.text_input("Suspension reason", key="rec_susp_reason")
            if c2.button("Suspend" if not r["suspended"] else "Lift suspension"):
                try:
                    services.suspend(actor, "recycler", r["recycler_id"], reason,
                                     undo=bool(r["suspended"]))
                    st.rerun()
                except services.ServiceError as exc:
                    st.error(str(exc))

    with tabs[5]:
        schools = services.list_schools()
        missing = [s for s in schools if s["lat"] is None or s["lon"] is None]
        if missing:
            st.error("Data defect - schools missing coordinates: "
                     + ", ".join(s["name"] for s in missing))
        elif schools:
            st.caption("Every school has pickup coordinates. New schools start at their LGA "
                       "centre - set the exact school location when you verify it.")
        with st.expander("Add one pickup point"):
            ui.add_school_form("admin_add_school", None)
        with st.expander("Import many pickup points (CSV)"):
            st.caption("For onboarding a whole network at once (an NGO's centres, an education "
                       "board's school list). Columns: name, state, lga, and optionally kind "
                       "(school, library, ngo_centre, place_of_worship, bookshop, "
                       "community_centre), handover_spot, hours, lat, lon. Imported points are "
                       "marked verified. Names already listed in the same state are skipped.")
            up = st.file_uploader("CSV file", type=["csv"], key="import_points")
            if up is not None and st.button("Import pickup points", type="primary"):
                import csv as _csv
                import io as _io
                text = up.getvalue().decode("utf-8-sig", errors="replace")
                result = services.import_pickup_points(
                    actor, list(_csv.DictReader(_io.StringIO(text))))
                st.success(f"{result['added']} added, {result['skipped']} already listed.")
                for err in result["errors"][:20]:
                    st.caption(err)
        if not schools:
            st.caption("No pickup points yet. Testers add their school when they sign up.")
        else:
            st.dataframe([{**s, "kind": config.POINT_KINDS.get(s.get("kind") or "school")}
                          for s in schools], hide_index=True)
            sname = st.selectbox("Edit school", [s["name"] for s in schools])
            s = next(x for x in schools if x["name"] == sname)
            with st.form("school_form"):
                ver = st.checkbox("Verified", value=bool(s["verified"]))
                lat = st.number_input("Latitude", value=float(s["lat"] or 0), format="%.4f")
                lon = st.number_input("Longitude", value=float(s["lon"] or 0), format="%.4f")
                if st.form_submit_button("Save school"):
                    services.save_school(actor, s["school_id"], verified=ver,
                                         lat=lat or None, lon=lon or None)
                    st.rerun()

    with tabs[6]:
        with db.connect() as conn:
            books = [dict(b) for b in conn.execute(
                "SELECT * FROM Books WHERE catalogue_status='unverified'")]
        if not books:
            st.caption("No seller-added titles waiting.")
        for b in books:
            with st.container(border=True):
                st.markdown(f"**{b['title']}** - {b['subject']}, {b['class_level']}, "
                            f"{b['edition_year']}")
                price = st.number_input("New price (seed)", value=int(b["new_price_ngn"]),
                                        step=100, key=f"cat_{b['book_id']}")
                if st.button("Approve title", key=f"catok_{b['book_id']}"):
                    services.approve_catalogue(actor, b["book_id"], int(price))
                    st.rerun()

    with tabs[7]:
        ui.sim_label()
        oid = st.number_input("Order ID", min_value=1, step=1, key="rec_oid")
        o = services.get_order(int(oid))
        if o:
            st.markdown(f"**{o['title']}** - {services.STATUS_TEXT.get(o['status'])}")
            rows = payments.reconciliation(int(oid))
            st.dataframe(rows, hide_index=True)
            st.download_button("Export reconciliation (CSV)", payments.reconciliation_csv(int(oid)),
                               file_name=f"bookloop-order-{oid}-reconciliation.csv",
                               mime="text/csv")
            with st.form("refund_form"):
                amt = st.number_input("Refund amount (₦) - leave 0 for a full refund",
                                      min_value=0, step=50)
                reason = st.text_input("Reason (required)")
                if st.form_submit_button("Record simulated refund"):
                    try:
                        payments.refund_payment(int(oid), int(amt) or None, reason, actor)
                        st.success("Simulated refund recorded.")
                    except services.ServiceError as exc:
                        st.error(str(exc))
        else:
            st.caption("No order with that ID.")

    with tabs[8]:
        st.caption("Admins can confirm recycle pickups on a recycler's behalf in the demo.")
        recycler_pickups(actor)

    with tabs[9]:
        pct = st.number_input("Commission %", min_value=5.0, max_value=10.0, step=0.5,
                              value=float(services.commission_pct()))
        if st.button("Save commission"):
            services.set_commission(actor, pct)
            st.success("Saved. New orders use this commission.")
        fee = st.number_input("Pickup point fee % (paid to the school or hub that hosts the "
                              "handover)", min_value=0.0,
                              max_value=float(config.SCHOOL_FEE_PCT_MAX), step=0.5,
                              value=float(services.school_fee_pct()))
        if st.button("Save pickup point fee"):
            services.set_school_fee(actor, fee)
            st.success("Saved. New orders use this fee.")
        st.caption("Sustainability: commission funds BookLoop; the pickup point fee pays the "
                   "schools and hubs that host handovers, so hosting is worth their time. "
                   "Production plan: 8% commission + 4% pickup point fee = seller keeps 88%. "
                   f"CO2 factor {config.CO2_KG_PER_KG_PAPER} kg CO2e per kg paper (modelling "
                   "assumption).")

    with tabs[10]:
        st.caption("Append-only. Rows cannot be edited or deleted.")
        st.dataframe(services.audit_log(), hide_index=True)

    with tabs[11]:
        mode = db.data_mode()
        st.markdown(f"Current data: **{'Pilot - real testers' if mode == 'pilot' else 'Sample demo data'}**"
                    f" since {ui.fmt_date(db.data_since())}.")
        st.warning("Both options drop ALL data: every account, school, listing and order is "
                   "removed. Export anything you need first.")
        modes = [
            "Empty pilot - real testers add their own schools and books",
            "Sample demo data - the Appendix E baseline (backup for judging)"]
        choice = st.radio("Start again with", modes[1:] if actor.get("is_demo") else modes,
                          key="reset_mode")
        st.markdown("**Backup first.** Download the database and every tester photo as one zip.")
        if actor.get("is_demo"):
            st.caption("Backups are off for the shared demo admin: they hold account data.")
        elif st.button("Prepare backup", icon=":material/backup:"):
            st.session_state.backup_zip = db.backup_zip()
        if st.session_state.get("backup_zip") and not actor.get("is_demo"):
            st.download_button("Download backup (.zip)", st.session_state.backup_zip,
                               file_name=f"bookloop-backup-{db.now():%Y%m%d-%H%M}.zip",
                               mime="application/zip")
        typed = st.text_input("Type RESET to confirm")
        if st.button("Reset data", type="primary", disabled=typed != "RESET"):
            with st.spinner("Resetting..."):
                db.reset_demo("pilot" if choice.startswith("Empty") else "demo")
                services.invalidate_caches()
                ml.load_model.cache_clear()
            ui.sign_out()
            ui.flash("Data reset. Sign in again with a demo account or a new account.")
            ui.go("home")


if role == "recycler":
    recycler_pickups(user)
elif role == "sponsor":
    sponsor_page(user)
else:
    admin_page(user)
