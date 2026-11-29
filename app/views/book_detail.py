"""Page 3 - Book Detail (FR-21, FR-23, FR-25, FR-36, Flow B and Flow D)."""
import streamlit as st

from app import components as ui
from app import config, db, location, rules, services

user = ui.current_user()
loc = ui.buyer_location(user)

raw = st.query_params.get("listing") or st.session_state.get("last_listing")
try:
    listing_id = int(raw)
except (TypeError, ValueError):
    listing_id = None
lst = services.get_listing(listing_id) if listing_id else None
if not lst:
    st.info("We could not find that book. It may have been sold or withdrawn.")
    if st.button("Find another book", type="primary"):
        ui.go("search")
    st.stop()
st.session_state.last_listing = listing_id
lst = location.annotate_distances(loc, [lst])[0]

if st.button("Back to results", icon=":material/arrow_back:", type="tertiary"):
    ui.go("search")

left, right = st.columns([2, 3], gap="large")
with left:
    photos = lst["photos"] or [lst["cover_path"]]
    ui.photo(photos[0], lst["title"], width=240)
    if len(photos) > 1:
        with st.container(horizontal=True):
            for p in photos[1:]:
                with st.container(width=110):
                    ui.photo(p, lst["title"])

with right:
    st.header(lst["title"])
    st.caption(f"{lst['subject']} - {lst['class_level']}"
               + (f" - {lst['exam_tag']}" if lst["exam_tag"] != "None" else "")
               + f" - {lst['edition_year']} edition")
    if lst["catalogue_status"] == "unverified":
        st.badge("Title added by the seller - not yet checked by BookLoop", color="gray")
    ui.band_badge(lst["health_score"])
    if lst["triage"] == config.TRIAGE_REPAIR:
        st.badge("Needs repair", color="orange", icon=":material/build:")

    with st.container(border=True):
        st.markdown(f"### {rules.naira(lst['asking_price_ngn'])}")
        st.markdown(f"New copy: ~~{rules.naira(lst['new_price_ngn'])}~~ - "
                    f"**You save {lst['saving_pct']}%**")
        st.caption("New-copy price is a seed reference price.")

    with st.container(border=True):
        st.markdown(f"**Pickup point:** {lst['pickup_school']} ({lst['pickup_point_label']})")
        st.markdown(f"**Area:** {lst['area_label']}")
        if not lst.get("pickup_verified"):
            st.caption("This pickup point was added by a tester and is not yet verified by "
                       "BookLoop. Distance uses the centre of its LGA until it is checked.")
        if lst["distance_km"] is not None:
            st.markdown(f"**Pickup distance:** {lst['distance_km']:.1f} km - {lst['range_label']}")
            st.caption(f"Straight-line distance from {loc['label']} to the school. Not road "
                       "distance or travel time.")
        else:
            st.caption("Set your school or area to see distances.")
            ui.location_control(user, "detail_loc")
        st.caption(f"Pickup hours: {lst['pickup_hours']}. Handover happens only at the school. "
                   "No home addresses or phone numbers are shared.")

    with st.container(border=True):
        badge = " - Verified by school" if lst["seller_verified"] else ""
        rating = (f"{lst['seller_rating']:.1f} of 5 from {lst['seller_rating_count']} ratings"
                  if lst["seller_rating_count"] else "No ratings yet")
        st.markdown(f"**Seller:** {lst['seller_display']}{badge}")
        st.caption(f"{rating} - {lst['seller_books_sold']} books sold")

    # ---- Buy / Reserve -------------------------------------------------------------
    intent = st.session_state.get("intent") or {}
    buying = intent.get("action") == "buy" and intent.get("listing") == listing_id
    is_own = bool(user) and user["user_id"] == lst["seller_id"]

    if lst["status"] != "live":
        st.warning("This copy was just reserved." if lst["status"] == "reserved"
                   else "This copy is no longer available.")
    elif lst["girls_first_active"] and user and user.get("gender") != "female" and not is_own:
        until = db.parse(lst["girls_first_until"])
        st.info(f"Girls First until {until:%d %b %Y, %H:%M} - you can buy it after then if it is "
                "still available.", icon=":material/favorite:")
        if st.button("Notify me", icon=":material/notifications:"):
            services.add_wishlist(user["user_id"], book_id=lst["book_id"])
            st.success("We will let you know if another copy is listed or this one opens up.")
    else:
        if lst["girls_first_active"]:
            until = db.parse(lst["girls_first_until"])
            st.badge(f"Girls First - opens to everyone {until:%d %b %Y, %H:%M}", color="violet",
                     icon=":material/favorite:")
        if not buying and st.button("Buy this book", type="primary", icon=":material/shopping_cart:",
                                    width="stretch"):
            st.session_state.intent = {"action": "buy", "listing": listing_id}
            st.rerun()

    if buying and lst["status"] == "live":
        if not user:
            ui.auth_prompt("buy this book", "buy_auth")
        else:
            ok, reason = services.can_reserve(user, lst)
            if not ok:
                st.error(reason)
            else:
                with st.container(border=True):
                    st.markdown("**Confirm before you pay**")
                    split = rules.split_price(lst["asking_price_ngn"], services.commission_pct(),
                                              services.school_fee_pct())
                    vmax = services.max_vouchers(user, lst["asking_price_ngn"])
                    vouchers = 0
                    if vmax:
                        vouchers = st.number_input(
                            f"Use Loop Points vouchers (100 points = ₦100 off, up to {vmax})",
                            min_value=0, max_value=vmax, value=0, step=1)
                    pays = split["price_ngn"] - vouchers * config.VOUCHER_VALUE_NGN
                    fee = split["school_fee_ngn"]
                    st.table({"Item": ["Book price", "BookLoop commission (included in the price)",
                                       "Pickup point fee (included in the price)",
                                       "Points voucher", "You pay"],
                              "Amount": [rules.naira(split["price_ngn"]),
                                         rules.naira(split["commission_ngn"]),
                                         rules.naira(fee) if fee else "₦0 (partner pickup point)",
                                         f"- {rules.naira(vouchers * 100)}", rules.naira(pays)]})
                    dist = (f"{lst['distance_km']:.1f} km from you ({lst['range_label']})"
                            if lst["distance_km"] is not None else lst["area_label"])
                    st.markdown(f"**Pickup:** {lst['pickup_school']} - {lst['pickup_point_label']}"
                                f", {lst['area_label']}. Pickup distance: {dist}.")
                    st.caption("After payment you get a 4-digit pickup code. Meet the seller at "
                               "the pickup point and show it, or collect from the desk.")
                    confirm = st.checkbox(f"I will collect this book at {lst['pickup_school']}")
                    c1, c2 = st.columns(2)
                    if c1.button("Reserve and go to simulated checkout", type="primary",
                                 disabled=not confirm, width="stretch"):
                        try:
                            order = services.create_order(user, listing_id, loc, vouchers)
                            st.session_state.intent = None
                            ui.go("checkout", order=order["order_id"])
                        except services.ServiceError as exc:
                            st.error(str(exc))
                            if "just reserved" in str(exc):
                                others = services.other_copies(lst["book_id"], listing_id, loc)
                                if others:
                                    st.caption("Other copies of this title:")
                                    ui.card_grid(others[:4], "other_dup")
                    if c2.button("Not now", width="stretch"):
                        st.session_state.intent = None
                        st.rerun()
                    ui.sim_label()

    with st.container(horizontal=True):
        if st.button("Save to wishlist", icon=":material/bookmark_add:"):
            st.session_state.intent = {"action": "wishlist", "listing": listing_id}
        if lst["triage"] == config.TRIAGE_REPAIR and st.button(
                "Too worn? How recycling works", icon=":material/recycling:", type="tertiary"):
            ui.go("recycle")
    if (st.session_state.get("intent") or {}).get("action") == "wishlist":
        u = ui.require_user("save this book to your wishlist", "wish_detail")
        if u:
            services.add_wishlist(u["user_id"], book_id=lst["book_id"], state=u.get("state"))
            st.session_state.intent = None
            st.success("Saved. We will tell you if the price drops or a cheaper copy is listed "
                       "in your state.")

st.subheader("Condition", divider="green")
st.markdown(f"**Health Score {lst['health_score']} of 100 - {rules.band_label(lst['health_score'])}**")
st.progress(lst["health_score"] / 100)
rows = []
for key, question, options in config.HEALTH_QUESTIONS:
    pts = lst[key]
    best = options[0][1]
    rows.append({"Question": question, "Answer": rules.answer_label(key, pts),
                 "Points": f"{pts} of {best}"})
st.table(rows)
if lst["price_reasons"]:
    st.markdown("**Why this price**")
    for r in lst["price_reasons"]:
        st.markdown(f"- {r}")

others = services.other_copies(lst["book_id"], listing_id, loc)
if others:
    st.subheader("Other copies of this title", divider="green")
    ui.card_grid(others[:4], "other")
