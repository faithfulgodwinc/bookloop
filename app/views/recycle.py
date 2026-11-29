"""Page 6 - Recycle (Flow C, FR-27 to FR-31)."""
import streamlit as st

from app import components as ui
from app import config, rules, services

user = ui.current_user()

st.header("Recycle")
st.markdown("Some books are too damaged to resell. Do not burn or dump them.  \n"
            "Drop them at your school. They wait in your cluster's pool until there is enough "
            "for one pickup.  \n"
            "A verified recycler collects, weighs and pays by weight. You earn +20 points per "
            "book.")

schools = services.list_schools()
if not schools:
    st.info("No school drop-off points yet. Add your school in Profile (or when you sign up) "
            "and it becomes your recycle drop-off point.", icon=":material/school:")
    if user and st.button("Add my school", type="primary"):
        ui.go("profile")
    st.stop()
default_school = (user or {}).get("school_id")
names = [s["name"] for s in schools]
idx = next((i for i, s in enumerate(schools) if s["school_id"] == default_school), 0)
school_name = st.selectbox("Your school (drop-off point)", names, index=idx, key="rec_school")
school = next(s for s in schools if s["name"] == school_name)
pool = services.pool_status(school["cluster_id"])

with st.container(border=True):
    st.markdown(f"**This cluster ({school['cluster_id']}): {pool['kg']:.1f} kg of "
                f"{pool['threshold_kg']:.0f} kg for the next pickup**")
    st.progress(min(1.0, pool["kg"] / pool["threshold_kg"]))
    if pool["items"]:
        st.caption(f"{pool['items']} books waiting. A pickup is proposed at 20 kg, or 14 days "
                   "after the oldest book arrives - whichever comes first.")
    else:
        st.caption("No books waiting in this cluster yet. Yours could start the next pickup.")
    for s in pool["scheduled"]:
        st.info(f"Pickup {s['status']}: {ui.fmt_date(s['scheduled_date'])}, "
                f"{config.PICKUP_WINDOW} - about {s['est_kg']:.1f} kg.",
                icon=":material/local_shipping:")

options = services.nearest_recyclers(school["cluster_id"])
if options:
    rec = options[0]
    with st.container(border=True):
        st.markdown(f"**Nearest verified recycler: {rec['business_name']}**")
        st.badge("Verified recycler", color="green", icon=":material/verified:")
        st.caption(f"{rules.naira(rec['rate_per_kg_ngn'])} per kg - {rec['distance_km']:.1f} km "
                   "from your school cluster (straight line).")
        route = services.route_recycle(1, school)
        st.markdown(f"One book: about {rules.naira(route['quote_ngn'])}. "
                    f"Whole cluster pool now: about "
                    f"{rules.naira(pool['kg'] * rec['rate_per_kg_ngn'])}.")
        st.caption(route["note"])

st.subheader("Add a book to recycle", divider="green")
if st.button("Add a book", type="primary", icon=":material/add:"):
    st.session_state.intent = {"action": "recycle"}
if (st.session_state.get("intent") or {}).get("action") == "recycle":
    u = ui.require_user("recycle a book", "rec_auth")
    if u:
        books = services.search_catalogue("", limit=500)
        title = st.selectbox("Which book?", [f"{b['title']} ({b['class_level']})" for b in books],
                             index=None, placeholder="Type to search", key="rec_book")
        labels = [f"{r['business_name']} - {rules.naira(r['rate_per_kg_ngn'])}/kg - "
                  f"{r['distance_km']:.1f} km" for r in options[:2]]
        pick = st.radio("Recycler", labels, index=0, key="rec_pick") if labels else None
        reason = None
        if labels and pick != labels[0]:
            reason = st.text_input("Why the second-nearest? (logged)", key="rec_reason")
        if st.button("Confirm drop at school pool", disabled=title is None):
            book = books[[f"{b['title']} ({b['class_level']})" for b in books].index(title)]
            chosen = options[labels.index(pick)]["recycler_id"] if labels else None
            res = services.add_recycle_item(u, school["school_id"], book_id=book["book_id"],
                                            recycler_id=chosen, choice_reason=reason)
            st.session_state.intent = None
            ui.flash(f"Added. This cluster now has {res['pool']['kg']:.1f} kg of "
                     f"{res['pool']['threshold_kg']:.0f} kg. +20 points when it is weighed.")
            st.rerun()

if user:
    items = services.user_recycle_items(user["user_id"])
    if items:
        st.subheader("My recycle items", divider="green")
        st.dataframe([{"Book": i["title"] or "Book", "Cluster": i["cluster_id"],
                       "Status": i["pickup_status"], "Added": ui.fmt_date(i["created_at"]),
                       "Points": str(i["points_awarded"]) if i["points_awarded"] else "When weighed"} for i in items[:30]],
                     hide_index=True)
