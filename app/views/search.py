"""Page 2 - Search / Browse (FR-19, FR-20, FR-60). Filters persist in session state."""
import streamlit as st

from app import components as ui
from app import config, services

user = ui.current_user()
loc = ui.buyer_location(user)
f = st.session_state.filters
opts = services.filter_options()

st.header("Find a book")
with st.container(horizontal=True, vertical_alignment="bottom"):
    q = st.text_input("Search title, subject or author", value=f.get("q", ""), key="s_q")
    ui.location_control(user, "search_loc")


def _idx(options, value):
    return options.index(value) if value in options else None


with st.expander("Filters", expanded=bool(len([v for v in f.values() if v]) > 1),
                 icon=":material/tune:"):
    c1, c2, c3 = st.columns(3)
    subject = c1.selectbox("Subject", opts["subjects"], index=_idx(opts["subjects"],
                                                                   f.get("subject")),
                           placeholder="Any subject", key="s_subject")
    cls = c2.selectbox("Class", opts["classes"], index=_idx(opts["classes"], f.get("class_level")),
                       placeholder="Any class", key="s_class")
    state = c3.selectbox("State", opts["states"], index=_idx(opts["states"], f.get("state")),
                         placeholder="Any state", key="s_state")
    cluster = c1.selectbox("School cluster", opts["clusters"],
                           index=_idx(opts["clusters"], f.get("cluster")),
                           placeholder="Any cluster", key="s_cluster")
    bands = {"Good to resell (70-100)": "Resell", "Fair - needs repair (40-69)": "Repair/Donate"}
    band_lbl = next((k for k, v in bands.items() if v == f.get("band")), None)
    band = c2.selectbox("Condition", list(bands), index=_idx(list(bands), band_lbl),
                        placeholder="Any condition", key="s_band")
    exam = c3.selectbox("Exam tag", config.EXAM_TAGS, index=_idx(config.EXAM_TAGS,
                                                                f.get("exam_tag")),
                        placeholder="Any", key="s_exam")
    max_price = c1.number_input("Max price (₦)", min_value=0, step=500,
                                value=int(f.get("max_price") or 0), key="s_max",
                                help="0 means no limit")
    radius_labels = ["Any distance" if r is None else f"{r} km" for r in config.RADIUS_OPTIONS_KM]
    cur_r = f.get("radius_km")
    radius = c2.selectbox("Maximum distance", radius_labels,
                          index=config.RADIUS_OPTIONS_KM.index(cur_r)
                          if cur_r in config.RADIUS_OPTIONS_KM else 0, key="s_radius")
    gf_only = c3.toggle("Girls First only", value=bool(f.get("girls_first_only")), key="s_gf")

sort = st.segmented_control("Sort", config.SORT_OPTIONS, default=f.get("sort") or "Best match",
                            key="s_sort", required=True)

new_f = {"q": q, "subject": subject, "class_level": cls, "state": state, "cluster": cluster,
         "band": bands.get(band) if band else None, "exam_tag": exam,
         "max_price": max_price or None,
         "radius_km": config.RADIUS_OPTIONS_KM[radius_labels.index(radius)],
         "girls_first_only": gf_only, "sort": sort}
if new_f != f:
    st.session_state.filters = new_f
    st.session_state.search_page = 1
f = new_f

with st.container(horizontal=True):
    if st.button("Clear all", icon=":material/filter_alt_off:"):
        st.session_state.filters = {}
        st.session_state.search_page = 1
        for k in list(st.session_state):
            if k.startswith("s_"):
                del st.session_state[k]
        st.rerun()

if f.get("radius_km") and not loc:
    st.caption("Set your school or area to use the distance filter.")

res = services.search_listings(f, st.session_state.search_page, loc)
st.markdown(f"**{res['total']} books**")

if res["total"] == 0:
    if f.get("radius_km") and loc:
        st.info(f"No books within {f['radius_km']} km of you yet. Here are the nearest copies "
                "we have:", icon=":material/near_me:")
        with st.container(horizontal=True):
            wider = [r for r in config.RADIUS_OPTIONS_KM if r and r > f["radius_km"]]
            if wider and st.button(f"Widen to {wider[0]} km"):
                st.session_state.filters = {**f, "radius_km": wider[0]}
                st.session_state.pop("s_radius", None)
                st.rerun()
            if st.button("Clear distance filter"):
                st.session_state.filters = {**f, "radius_km": None}
                st.session_state.pop("s_radius", None)
                st.rerun()
        ui.card_grid(services.nearest_copies(f, loc), "nearest")
    elif f.get("state") and not any(f.get(k) for k in ("q", "subject", "class_level", "band",
                                                       "exam_tag", "max_price",
                                                       "girls_first_only", "cluster")):
        st.info(f"No used copies in {f['state']} yet. Books in nearby states:")
        others = services.search_listings({**f, "state": None, "sort": "Nearest first"}, 1, loc)
        ui.card_grid(others["results"][:8], "nearby_states")
    else:
        st.info("No books match those filters yet. Try removing one filter, or save a wishlist "
                "alert and we will notify you.", icon=":material/search_off:")
        with st.container(horizontal=True):
            if st.button("Clear filters"):
                st.session_state.filters = {}
                for k in list(st.session_state):
                    if k.startswith("s_"):
                        del st.session_state[k]
                st.rerun()
            if st.button("Wishlist alert", icon=":material/notifications_active:"):
                st.session_state.intent = {"action": "wishlist_alert"}
        if (st.session_state.get("intent") or {}).get("action") == "wishlist_alert":
            u = ui.require_user("save a wishlist alert", "wish_auth")
            if u:
                services.add_wishlist(u["user_id"], filters=f, state=f.get("state") or u["state"])
                st.session_state.intent = None
                st.success("Saved. We will notify you when a matching book is listed.")
else:
    ui.card_grid(res["results"], "res")
    if res["pages"] > 1:
        with st.container(horizontal=True, vertical_alignment="center"):
            if st.button("Previous", disabled=res["page"] <= 1):
                st.session_state.search_page = res["page"] - 1
                st.rerun()
            st.caption(f"Page {res['page']} of {res['pages']}")
            if st.button("Next", disabled=res["page"] >= res["pages"]):
                st.session_state.search_page = res["page"] + 1
                st.rerun()
st.caption("New-copy prices are seed reference prices. Pickup distance is a straight-line figure to the school "
           "pickup point.")
