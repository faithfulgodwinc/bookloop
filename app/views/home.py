"""Page 1 - Home (Section 7.2). Identical for guests: real listings, never a login page."""
import streamlit as st

from app import components as ui
from app import db, services

user = ui.current_user()
loc = ui.buyer_location(user)
pilot = db.data_mode() == "pilot"

st.subheader("Buy the book you need for half the price. Sell the one you finished.")
if pilot:
    st.caption("Live pilot - every book here is a real copy listed by a student, photographed "
               "by them. Payments are simulated: no real money moves.")
with st.form("home_search", border=False):
    row = st.container(horizontal=True, vertical_alignment="bottom")
    q = row.text_input("Search by title, subject or author", placeholder="e.g. New General "
                       "Mathematics", key="home_q")
    if row.form_submit_button("Search", type="primary", icon=":material/search:"):
        st.session_state.filters = {"q": q}
        st.session_state.search_page = 1
        ui.go("search")

with st.container(horizontal=True, gap="small"):
    for title, text, target, icon in (
            ("Sell", "List a book from a finished class. Get a fair price in minutes.", "sell",
             ":material/sell:"),
            ("Buy cheap", "Find your class books at 50-70% off a new copy. School pickup only.",
             "search", ":material/shopping_bag:"),
            ("Recycle", "Too damaged to resell? Drop it at school. A verified recycler collects "
                        "it by weight.", "recycle", ":material/recycling:")):
        with st.container(border=True, width=260):
            st.markdown(f"**{title}**")
            st.caption(text)
            if st.button(f"Go to {title.lower()}", key=f"flow_{target}", icon=icon):
                ui.go(target)

near = services.near_you(loc, state=(user or {}).get("state"), limit=8)
shelf = services.girls_first_shelf(loc, limit=8)

if not near:
    with st.container(border=True):
        st.markdown("**No books listed yet. Be the first.**")
        st.caption("Take a photo of a book from a class you finished, answer six quick "
                   "questions and get a fair price. It takes about three minutes.")
        if st.button("Sell a book", type="primary", icon=":material/add_a_photo:",
                     key="first_sell"):
            ui.go("sell")
else:
    if shelf:
        st.subheader("Girls First", divider="green")
        st.caption("High-demand core books open to girls first for 48 hours, then to "
                   "everyone. The price never changes.")
        ui.card_grid(shelf, "gf")

    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Near you")
        ui.location_control(user, "home_loc")
    if loc:
        st.caption(f"Ordered by pickup distance from {loc['label']}. Straight-line distance to "
                   "the school pickup point.")
    else:
        st.caption("Set your school or area to see distances.")
    ui.card_grid(near, "near")

st.divider()
ui.impact_strip()
