"""Page 4 - Sell a Book (Flow A, FR-05 to FR-18, FR-27, FR-57).

A guest may fill the whole draft; sign-in is asked only at Publish / Send to recycling,
and the draft (answers and photos) survives sign-in because it lives in session state
outside widget keys (FR-66, NFR-37).
"""
import streamlit as st

from app import components as ui
from app import config, rules, services

user = ui.current_user()
d = st.session_state.sell_draft
d.setdefault("step", 1)
d.setdefault("answers", {})
d.setdefault("photos", {})

st.header("Sell a book")

if d.get("done"):
    lst = services.get_listing(d["done"])
    st.success("Your book is live", icon=":material/check_circle:")
    if lst:
        st.markdown(f"**{lst['title']}** - {rules.naira(lst['asking_price_ngn'])} at "
                    f"{lst['pickup_school']}. Buyers save {lst['saving_pct']}% against new.")
        if lst["girls_first_active"]:
            st.info("This book opens to girls first for 48 hours, then to everyone. The price "
                    "does not change.", icon=":material/favorite:")
        st.caption("+50 points when it sells.")
        c1, c2 = st.columns(2)
        if c1.button("View my listing", type="primary"):
            st.session_state.sell_draft = {}
            ui.go("book", listing=lst["listing_id"])
        if c2.button("Sell another book"):
            st.session_state.sell_draft = {}
            st.rerun()
    st.stop()
if d.get("recycled"):
    st.success("Sent to recycling. Drop the book at your school pool.",
               icon=":material/recycling:")
    pool = d["recycled"]
    if not pool["items"] and pool["scheduled"]:
        nxt = services.get_pickup(pool["scheduled"][0]["pickup_id"])
        st.markdown(f"### The box is full: {nxt['est_kg']:.1f} kg")
        st.markdown(f"**{nxt['business_name']}** has been told. Pickup booked for "
                    f"**{ui.fmt_date(nxt['scheduled_date'])}, {config.PICKUP_WINDOW}**.")
        st.progress(1.0)
        if st.button("List another book", key="full_again"):
            st.session_state.sell_draft = {}
            st.rerun()
        st.stop()
    st.markdown(f"This cluster: **{pool['kg']:.1f} kg of {pool['threshold_kg']:.0f} kg** for the "
                "next pickup.")
    st.progress(min(1.0, pool["kg"] / pool["threshold_kg"]))
    st.caption("You earn +20 points when the recycler weighs the pickup.")
    if st.button("List another book"):
        st.session_state.sell_draft = {}
        st.rerun()
    st.stop()

step = d["step"]
st.caption(f"Step {step} of 4")
st.progress(step / 4)
if not user:
    st.caption("You can fill this in now. We will ask you to sign in when you publish.")

# ---- Step 1: find your book -------------------------------------------------------
if step == 1:
    st.subheader("Find your book")
    book = services.get_book(d["book_id"]) if d.get("book_id") else None
    if book:
        st.markdown(f"Selected: **{book['title']}** ({book['class_level']}, {book['subject']})")
    q = st.text_input("Title, subject or class", key="sell_q", placeholder="e.g. Modern Biology")
    if q:
        hits = services.search_catalogue(q, limit=8)
        if not hits:
            st.caption("No match in the catalogue. Enter it yourself below.")
        for b in hits:
            if st.button(f"{b['title']} - {b['class_level']} ({b['edition_year']})",
                         key=f"pick_{b['book_id']}", width="stretch"):
                d["book_id"] = b["book_id"]
                d["step"] = 2
                st.rerun()
    with st.expander("My book is not in the list"):
        with st.form("manual_book", border=False):
            title = st.text_input("Title")
            subject = st.selectbox("Subject", config.SUBJECTS)
            cls = st.selectbox("Class", config.CLASS_LEVELS, index=9)
            year = st.number_input("Edition year", min_value=1990, max_value=2026, value=2020)
            exam = st.selectbox("Exam tag", config.EXAM_TAGS, index=3)
            if st.form_submit_button("Use this book"):
                d["manual"] = {"title": title, "subject": subject, "class_level": cls,
                               "edition_year": int(year), "exam_tag": exam}
                if not title.strip():
                    st.error("Please enter the title.")
                else:
                    d["step"] = 2
                    st.rerun()
    if book and st.button("Next", type="primary"):
        d["step"] = 2
        st.rerun()

# ---- Step 2: photos --------------------------------------------------------------
elif step == 2:
    st.subheader("Photos")
    st.caption("Front cover is required. Spine and the worst-damaged page are optional. "
               "JPG or PNG, up to 5 MB each.")
    for slot, label in (("cover", "Front cover"), ("spine", "Spine (optional)"),
                        ("damage", "Worst-damaged page (optional)")):
        up = st.file_uploader(label, type=["jpg", "jpeg", "png"], key=f"up_{slot}")
        if up is not None and d["photos"].get(slot, {}).get("name") != up.name:
            try:
                data, h = services.compress_photo(up.getvalue())
                d["photos"][slot] = {"name": up.name, "data": data, "hash": h}
            except services.ServiceError as exc:
                st.error(str(exc))
        if slot in d["photos"]:
            st.image(d["photos"][slot]["data"], width=140)
    c1, c2 = st.columns(2)
    if c1.button("Back"):
        d["step"] = 1
        st.rerun()
    if c2.button("Next", type="primary", disabled="cover" not in d["photos"]):
        d["step"] = 3
        st.rerun()

# ---- Step 3: condition -------------------------------------------------------------
elif step == 3:
    st.subheader("Condition")
    st.caption("Answer all six questions. Only these answers set the Health Score.")
    for key, question, options in config.HEALTH_QUESTIONS:
        labels = [o[0] for o in options]
        prev = d["answers"].get(key)
        choice = st.radio(question, labels, index=labels.index(prev) if prev in labels else None,
                          key=f"q_{key}", horizontal=True)
        if choice:
            d["answers"][key] = choice
    complete = len(d["answers"]) == len(config.HEALTH_QUESTIONS)
    c1, c2 = st.columns(2)
    if c1.button("Back"):
        d["step"] = 2
        st.rerun()
    if c2.button("See my score and price", type="primary", disabled=not complete):
        d["step"] = 4
        st.rerun()

# ---- Step 4: price and pickup -------------------------------------------------------
elif step == 4:
    st.subheader("Your price and pickup")
    if d.get("manual") and not d.get("book_id") and user:
        book = services.add_manual_book(user["user_id"], **d["manual"])
        d["book_id"] = book["book_id"]
    if d.get("book_id"):
        book = services.get_book(d["book_id"])
    else:
        m = d["manual"]
        book = {**m, "book_id": None, "new_price_ngn": 5000, "author": "", "catalogue_status":
                "unverified"}
    schools = services.list_schools()
    default_school = (user or {}).get("school_id") or d.get("pickup_school_id")
    names = [s["name"] for s in schools]
    idx = next((i for i, s in enumerate(schools) if s["school_id"] == default_school), None)
    school_name = st.selectbox("School pickup point", names, index=idx,
                               placeholder="Choose your school", key="sell_school")
    school = next((s for s in schools if s["name"] == school_name), None)
    with st.expander("My school or pickup point is not listed", expanded=not schools):
        ui.add_school_form("sell_add_school", user)
    if school:
        d["pickup_school_id"] = school["school_id"]
        if not school["verified"]:
            st.caption("This pickup point is new and not yet verified by BookLoop. You can still "
                       "list - buyers see a 'not yet verified' note.")
    ev = services.evaluate_listing(book, d["answers"], user, school)
    score, tri = ev["score"], ev["triage"]

    st.markdown(f"## Score {score} - {ev['band_label']}")
    ui.band_badge(score)
    with st.expander("See the six parts of your score"):
        st.table([{"Question": q, "Answer": d["answers"][k],
                   "Points": f"{ev['points'][k]} of {o[0][1]}"}
                  for k, q, o in config.HEALTH_QUESTIONS])

    if tri == config.TRIAGE_RECYCLE:
        st.warning("This book scored below 40, so it cannot be sold. It can still be recycled "
                   "properly - never burnt or dumped.", icon=":material/recycling:")
        if school:
            route = services.route_recycle(1, school)
            options = route["alternatives"]
            pick = st.radio("Recycler", [f"{r['business_name']} - verified - "
                                         f"{rules.naira(r['rate_per_kg_ngn'])}/kg - "
                                         f"{r['distance_km']:.1f} km" for r in options],
                            index=0, key="sell_rec")
            chosen = options[[f"{r['business_name']} - verified - "
                              f"{rules.naira(r['rate_per_kg_ngn'])}/kg - {r['distance_km']:.1f} km"
                              for r in options].index(pick)]
            reason = None
            if chosen["recycler_id"] != options[0]["recycler_id"]:
                reason = st.text_input("Why the second-nearest recycler? (logged)",
                                       key="sell_rec_reason")
            st.markdown(f"Estimate for this book: **{rules.naira(route['quote_ngn'])}** "
                        f"({route['est_kg']} kg x {rules.naira(chosen['rate_per_kg_ngn'])}/kg)")
            st.caption(route["note"] + " One book earns little on its own - the school cluster "
                       "pool batches books into one pickup.")
            st.markdown(f"This cluster: **{route['pool_total_kg_after']:.1f} kg of "
                        f"{route['pool_threshold_kg']:.0f} kg** after your book.")
            if st.button("Send to recycling", type="primary", icon=":material/recycling:"):
                d["intent_recycle"] = True
            if d.get("intent_recycle"):
                u = user or ui.require_user("recycle a book", "sell_rec_auth")
                if u:
                    bid = d.get("book_id") or services.add_manual_book(u["user_id"],
                                                                      **d["manual"])["book_id"]
                    res = services.add_recycle_item(u, school["school_id"], book_id=bid,
                                                    recycler_id=chosen["recycler_id"],
                                                    choice_reason=reason, answers=d["answers"])
                    st.session_state.sell_draft = {"recycled": res["pool"]}
                    st.rerun()
    else:
        donate = False
        if tri == config.TRIAGE_REPAIR:
            st.info("This book is in the Repair band. You can sell it at a repair price with a "
                    "'Needs repair' badge, or donate it for +30 points.", icon=":material/build:")
            donate = st.segmented_control("Choose", ["Sell at repair price", "Donate (₦0)"],
                                          default="Sell at repair price", key="sell_mode",
                                          required=True) == "Donate (₦0)"
        low, high = rules.price_band(book["new_price_ngn"], tri)
        pred = ev["price"]["price"]
        if not donate:
            st.markdown(f"**Predicted fair price: {rules.naira(pred)}**")
            for r in ev["price"]["reasons"]:
                st.markdown(f"- {r}")
            price = st.number_input("Your asking price (₦)", min_value=0, step=50,
                                    value=int(d.get("price") or pred), key="sell_price")
            d["price"] = int(price)
            in_band = rules.price_in_band(int(price), book["new_price_ngn"], tri)
            if not in_band:
                st.error(rules.price_out_of_band_message(book["new_price_ngn"], tri))
            else:
                st.caption(f"Allowed range {rules.naira(low)} to {rules.naira(high)}. Buyers save "
                           f"{rules.saving_pct(book['new_price_ngn'], int(price))}% against "
                           f"{rules.naira(book['new_price_ngn'])} new.")
        else:
            in_band = True
            price = 0
        if school:
            st.markdown(f"**Pickup location:** {school['name']} ({school['pickup_point_label']}), "
                        f"{school['lga']}, {school['state']}")
        confirm = st.checkbox("I will hand over the book at this school pickup point",
                              key="sell_confirm")
        dup_ok = False
        if d.get("dup_warning"):
            st.warning("This photo matches a listing from the last 7 days. If this is a "
                       "different copy, tick the box to continue. An admin will check it.")
            dup_ok = st.checkbox("This is a different copy", key="sell_dup")
        c1, c2 = st.columns(2)
        if c1.button("Back"):
            d["step"] = 3
            st.rerun()
        publish = c2.button("Publish", type="primary", icon=":material/publish:",
                            disabled=not (in_band and confirm and school))
        if publish:
            d["intent_publish"] = True
        if d.get("intent_publish"):
            u = user or ui.require_user("sell a book", "sell_auth")
            if u:
                try:
                    bid = d.get("book_id") or services.add_manual_book(
                        u["user_id"], **d["manual"])["book_id"]
                    d["book_id"] = bid
                    photos = [d["photos"][s]["data"] for s in ("cover", "spine", "damage")
                              if s in d["photos"]]
                    lst = services.create_listing(u, bid, photos, d["answers"],
                                                  None if donate else int(price),
                                                  school["school_id"], donate=donate,
                                                  confirm_duplicate=dup_ok)
                    st.session_state.sell_draft = {"done": lst["listing_id"]}
                    services.invalidate_caches()
                    st.rerun()
                except services.ServiceError as exc:
                    d["intent_publish"] = False
                    if str(exc) == "DUPLICATE_PHOTO":
                        d["dup_warning"] = True
                        st.rerun()
                    st.error(str(exc))
