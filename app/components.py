"""Shared UI components - built once, used everywhere (Section 7.5).

Session state holds only user_id, filters, drafts and intents; durable state is SQLite.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path

import streamlit as st

from app import config, db, location, rules, services

log = logging.getLogger("bookloop.ui")

PAGE_FILES = {
    "home": "app/views/home.py", "search": "app/views/search.py",
    "book": "app/views/book_detail.py", "checkout": "app/views/checkout.py",
    "sell": "app/views/sell.py", "my_books": "app/views/my_books.py",
    "recycle": "app/views/recycle.py", "impact": "app/views/impact.py",
    "leaderboard": "app/views/leaderboard.py", "school_admin": "app/views/school_admin.py",
    "admin": "app/views/admin.py", "profile": "app/views/profile.py",
    "signin": "app/views/signin.py",
}

DEMO_ACCOUNTS = [
    ("Adaeze - Buyer", "adaeze@demo.bookloop"),
    ("Tunde - Seller", "tunde@demo.bookloop"),
    ("Mr Okafor - School Admin", "okafor@demo.bookloop"),
    ("GreenPaper - Recycler", "greenpaper@demo.bookloop"),
    ("Sponsor", "sponsor@demo.bookloop"),
    ("Admin", "admin@demo.bookloop"),
]
DEMO_PASSWORD = "demo1234"  # printed in the README on purpose (Appendix D.4)


# ---- Session and identity -----------------------------------------------------

def init_state() -> None:
    defaults = {"user_id": None, "login_at": None, "loc_choice": None, "filters": {},
                "search_page": 1, "sell_draft": {}, "intent": None, "flash": None}
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def current_user() -> dict | None:
    uid = st.session_state.get("user_id")
    if not uid:
        return None
    login_at = st.session_state.get("login_at")
    if login_at and db.now() - login_at > timedelta(hours=config.SESSION_HOURS):
        sign_out()
        return None
    user = services.get_user(uid)
    if not user or user["status"] == "suspended" or services.demo_admin_blocked(user):
        sign_out()
        return None
    return user


def sign_in_as(user: dict) -> None:
    st.session_state.user_id = user["user_id"]
    st.session_state.login_at = db.now()
    st.session_state.loc_choice = None


def sign_out() -> None:
    for k in ("user_id", "login_at", "loc_choice", "intent"):
        st.session_state[k] = None


def flash(message: str, kind: str = "success") -> None:
    st.session_state.flash = (kind, message)


def show_flash() -> None:
    f = st.session_state.get("flash")
    if f:
        kind, msg = f
        st.session_state.flash = None
        if kind == "success":
            st.success(msg, icon=":material/check_circle:")
        else:
            st.info(msg, icon=":material/info:")


def go(page: str, **params) -> None:
    st.switch_page(PAGE_FILES[page], query_params={k: str(v) for k, v in params.items()} or None)


def buyer_location(user: dict | None) -> dict | None:
    return services.resolve_buyer_location(user, st.session_state.get("loc_choice"))


def access_denied() -> None:
    st.warning(config.ACCESS_DENIED, icon=":material/lock:")
    st.stop()


def fmt_date(ts: str | None, with_time: bool = False) -> str:
    dt = db.parse(ts)
    if not dt:
        return "-"
    return dt.strftime("%d %b %Y, %H:%M" if with_time else "%d %b %Y")


def guarded(fn):
    """NFR-29: no stack trace ever reaches the user."""
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except services.ServiceError as exc:
            st.error(str(exc), icon=":material/error:")
        except Exception:  # st.rerun/st.stop are BaseException and pass through  # noqa: BLE001
            log.exception("Unhandled UI error")
            st.error(config.GENERIC_ERROR, icon=":material/error:")
    return wrapper


# ---- Auth prompt (FR-66, FR-67, FR-69, Section 7.4) -------------------------------

def auth_prompt(action_text: str | None, key: str, on_success_rerun: bool = True) -> None:
    """Sign in form + one-tap demo accounts + instant sign-up, shown in context."""
    with st.container(border=True):
        st.markdown("**BookLoop**")
        if action_text:
            st.markdown(f"Sign in or create a free account to {action_text}. It takes under a "
                        "minute, with no confirmation email.")
        tab_in, tab_demo, tab_new = st.tabs(["Sign in", "Demo accounts", "Create account"])
        with tab_in:
            with st.form(f"{key}_signin", border=False):
                email = st.text_input("Email or phone", key=f"{key}_email")
                pw = st.text_input("Password", type="password", key=f"{key}_pw")
                ok = st.form_submit_button("Sign in", type="primary")
            if ok:
                user, err = services.login(email, pw)
                if err:
                    st.error(err)
                else:
                    sign_in_as(user)
                    if on_success_rerun:
                        st.rerun()
        with tab_demo:
            st.caption("One tap, no typing. Shared demo logins for judges - use Create account for real testing.")
            cols = st.container(horizontal=True)
            for label, email in DEMO_ACCOUNTS:
                if cols.button(label, key=f"{key}_demo_{email}"):
                    user, err = services.login(email, DEMO_PASSWORD)
                    if user:
                        sign_in_as(user)
                        if on_success_rerun:
                            st.rerun()
                    else:
                        st.error(err)
        with tab_new:
            signup_form(key, on_success_rerun)


def signup_form(key: str, on_success_rerun: bool = True) -> None:
    st.caption("No confirmation email. You will be signed in straight away.")
    schools = [s for s in services.list_schools() if (s.get("kind") or "school") == "school"]
    school_names = [s["name"] for s in schools] + ["My school is not listed"]
    with st.form(f"{key}_signup", border=False):
        name = st.text_input("Full name", key=f"{key}_su_name")
        role = st.selectbox("I am a", ["Student", "School Admin", "Recycler"],
                            key=f"{key}_su_role",
                            help="School Admin also covers anyone hosting a pickup point, such "
                                 "as a librarian or an NGO centre lead.")
        email = st.text_input("Email", key=f"{key}_su_email")
        pw = st.text_input("Password (at least 6 characters)", type="password",
                           key=f"{key}_su_pw")
        school = st.selectbox("School", school_names, index=None,
                              placeholder="Choose your school", key=f"{key}_su_school")
        st.caption("School not listed? Add it here - it becomes a pickup point straight away.")
        new_name = st.text_input("New school name (only if not listed)", key=f"{key}_su_nsn")
        c1, c2 = st.columns(2)
        new_state = c1.selectbox("Its state", config.STATES, index=None, placeholder="State",
                                 key=f"{key}_su_nss")
        lga_options = sorted({lg for s in location.LGAS.values() for lg in s})
        new_lga = c2.selectbox("Its LGA", lga_options, index=None, accept_new_options=True,
                               placeholder="Choose or type", key=f"{key}_su_nsl")
        cls = st.selectbox("Class (students)", config.CLASS_LEVELS, index=None,
                           placeholder="Choose your class", key=f"{key}_su_class")
        gender = st.selectbox("Gender (used only for Girls First, never shown)",
                              ["Female", "Male", "Prefer not to say"], index=2,
                              key=f"{key}_su_gender")
        submitted = st.form_submit_button("Create account", type="primary")
    if submitted:
        school_id = next((s["school_id"] for s in schools if s["name"] == school), None)
        state = next((s["state"] for s in schools if s["name"] == school), None) or new_state
        try:
            user = services.register_user(
                full_name=name, role={"Student": "student", "School Admin": "school_admin",
                                      "Recycler": "recycler"}[role],
                email=email, password=pw, school_id=school_id, class_level=cls, state=state,
                gender={"Female": "female", "Male": "male"}.get(gender, "prefer_not_to_say"),
                new_school=({"name": new_name, "state": new_state, "lga": new_lga or ""}
                            if (new_name or "").strip() and not school_id else None))
        except services.DuplicateEmail as exc:
            st.warning(f"{exc} Use the Sign in tab - your book or draft is kept.")
            return
        except services.ServiceError as exc:
            st.error(str(exc))
            return
        sign_in_as(user)
        flash(f"Welcome, {user['full_name'].split()[0]}. Your account is ready.")
        if on_success_rerun:
            st.rerun()


def add_school_form(key: str, user: dict | None) -> None:
    """Testers add their own school or a community hub as a pickup point (verified later)."""
    kinds = list(config.POINT_KINDS)
    with st.form(key, border=False):
        kind = st.selectbox("Type of pickup point", kinds,
                            format_func=lambda k: config.POINT_KINDS[k], key=f"{key}_kind",
                            help="Community hubs keep BookLoop working in school holidays and "
                                 "for students whose school hasn't joined.")
        name = st.text_input("Name", key=f"{key}_name")
        state = st.selectbox("State", config.STATES, index=None, placeholder="Choose a state",
                             key=f"{key}_state")
        lga_options = sorted({lg for s in location.LGAS.values() for lg in s})
        lga = st.selectbox("LGA", lga_options, index=None, accept_new_options=True,
                           placeholder="Choose or type your LGA", key=f"{key}_lga")
        label = st.text_input("Where exactly is the handover? (e.g. Library entrance)",
                              value="Main gate", key=f"{key}_label")
        hours = st.text_input("Opening hours", value="Mon-Fri, 2-4 pm", key=f"{key}_hours")
        ok = st.form_submit_button("Add pickup point")
    if ok:
        try:
            s = services.add_school(name=name, state=state, lga=lga or "",
                                    pickup_point_label=label or "Main gate",
                                    created_by=(user or {}).get("user_id"),
                                    make_admin=bool(user and user["role"] == "school_admin"),
                                    kind=kind, pickup_hours=hours)
            if user and not user.get("school_id") and kind == "school":
                services.update_profile(user["user_id"], school_id=s["school_id"],
                                        state=s["state"])
            flash(f"{s['name']} added as a pickup point.")
            st.rerun()
        except services.ServiceError as exc:
            st.error(str(exc))


def require_user(action_text: str, key: str) -> dict | None:
    """Ask for sign-in in context; return the user or None (caller stops)."""
    user = current_user()
    if user:
        return user
    auth_prompt(action_text, key)
    return None


# ---- Browser location (FR-58) - CCv2 inline component ----------------------------

_LOC_JS = """
export default function (component) {
  const { data, parentElement, setTriggerValue } = component
  const btn = parentElement.querySelector("#bl-loc")
  if (!btn) return
  const label = (data && data.label) || "Use my location"
  btn.textContent = label
  btn.onclick = () => {
    if (!navigator.geolocation) { setTriggerValue("result", { error: "unavailable" }); return }
    btn.disabled = true
    btn.textContent = "Finding your area..."
    navigator.geolocation.getCurrentPosition(
      (p) => { btn.disabled = false; btn.textContent = label;
               setTriggerValue("result", { lat: p.coords.latitude, lon: p.coords.longitude }) },
      (e) => { btn.disabled = false; btn.textContent = label;
               setTriggerValue("result", { error: (e && e.message) || "declined" }) },
      { timeout: 10000, maximumAge: 600000 })
  }
}
"""
_LOC_CSS = """
#bl-loc { font: inherit; padding: 0.45rem 0.9rem; min-height: 44px; border-radius: 8px;
  border: 1px solid #166534; background: #FFFFFF; color: #166534; cursor: pointer; }
#bl-loc:disabled { opacity: 0.6; }
"""
_LOC_STATE: dict = {}


def _location_component(refresh: bool = False):
    """Registered once; re-registered only if a new Streamlit runtime started."""
    if refresh or "c" not in _LOC_STATE:
        _LOC_STATE["c"] = st.components.v2.component(
        "bookloop_browser_location", html='<button id="bl-loc" type="button"></button>',
            css=_LOC_CSS, js=_LOC_JS)
    return _LOC_STATE["c"]


def browser_location_button(key: str) -> dict | None:
    try:
        res = _location_component()(key=key, data={"label": "Use my location"},
                                    on_result_change=lambda: None)
    except st.errors.StreamlitAPIException:
        res = _location_component(refresh=True)(key=key, data={"label": "Use my location"},
                                                on_result_change=lambda: None)
    value = getattr(res, "result", None)
    if isinstance(value, dict):
        if value.get("lat") is not None:
            return {"lat": location.round_browser_coord(value["lat"]),
                    "lon": location.round_browser_coord(value["lon"]),
                    "source": "browser", "label": "Your current area"}
        st.caption("Location was not shared. You can still pick your school or area.")
    return None


def location_control(user: dict | None, key: str) -> None:
    """Set my location: school, state + LGA, or browser location (FR-58). Never forced."""
    loc = buyer_location(user)
    label = f"Location: {loc['label']}" if loc else "Set my location"
    with st.popover(label, icon=":material/location_on:"):
        st.caption("Distances are straight-line pickup distances to the school, not road "
                   "distance or travel time.")
        schools = services.list_schools()
        school = st.selectbox("My school", [s["name"] for s in schools], index=None,
                              placeholder="Choose a school", key=f"{key}_school")
        if school and st.button("Use this school", key=f"{key}_use_school"):
            s = next(x for x in schools if x["name"] == school)
            st.session_state.loc_choice = {"lat": s["lat"], "lon": s["lon"], "source": "school",
                                           "label": s["name"]}
            st.rerun()
        st.divider()
        state = st.selectbox("State", list(location.LGAS), index=None,
                             placeholder="Choose a state", key=f"{key}_state")
        if state:
            lga = st.selectbox("LGA", list(location.LGAS[state]), key=f"{key}_lga")
            if st.button("Use this area", key=f"{key}_use_lga"):
                lat, lon = location.LGAS[state][lga]
                st.session_state.loc_choice = {"lat": lat, "lon": lon, "source": "manual",
                                               "label": f"{lga}, {state}"}
                st.rerun()
        st.divider()
        got = browser_location_button(f"{key}_browser")
        if got:
            st.session_state.loc_choice = got
            st.rerun()
        if st.session_state.get("loc_choice") and st.button("Clear location",
                                                            key=f"{key}_clear"):
            st.session_state.loc_choice = None
            st.rerun()


# ---- Visual building blocks -----------------------------------------------------

def band_badge(score: int) -> None:
    tri = rules.triage(score)
    color = {"Resell": "green", "Repair/Donate": "orange", "Recycle": "red"}[tri]
    st.badge(rules.score_text(score), color=color,
             icon={"Resell": ":material/verified:", "Repair/Donate": ":material/build:",
                   "Recycle": ":material/recycling:"}[tri])


def photo(path: str | None, title: str, width="stretch") -> None:
    """NFR-20: a failed image becomes a cover box with the title text."""
    full = None
    if path:
        if path.startswith(("uploads/", "data/uploads/")):
            full = config.UPLOADS_DIR / Path(path).name   # user photos on the storage volume
        else:
            full = config.ROOT / path                     # shipped seed covers
    if full and Path(full).exists():
        try:
            st.image(str(full), width=width)
            return
        except Exception:  # noqa: BLE001
            log.warning("Image failed: %s", path)
    with st.container(border=True, height=150, vertical_alignment="center"):
        st.markdown(f"**{title}**")
        st.caption("Book cover")


def distance_line(item: dict) -> str:
    if item.get("distance_text"):
        return (f"Pickup distance: {item['distance_text']} ({item['range_label']}) - "
                f"{item['area_label']}")
    return f"Pickup: {item.get('area_label') or ''}"


def listing_card(item: dict, key: str) -> None:
    with st.container(border=True, width=172, gap="xsmall"):
        photo(item["photos"][0] if item.get("photos") else item.get("cover_path"), item["title"])
        title = item["title"] if len(item["title"]) <= 60 else item["title"][:57] + "..."
        st.markdown(f"**{title}**")
        st.caption(f"{item['class_level']} - {item['subject']}")
        band_badge(item["health_score"])
        st.markdown(f"**{rules.naira(item['asking_price_ngn'])}** "
                    f"~~{rules.naira(item['new_price_ngn'])}~~  \nSave {item['saving_pct']}%")
        if item.get("distance_text"):
            st.caption(f"{item['distance_text']} - {item['pickup_school']}")
        else:
            st.caption(f"{item['pickup_school']}, {item['area_label']}")
        if item.get("pickup_verified") == 0:
            st.caption("New pickup point - not yet verified")
        if item.get("girls_first_active"):
            until = db.parse(item["girls_first_until"])
            st.badge(f"Girls First - opens to everyone {until:%d %b, %H:%M}", color="violet",
                     icon=":material/favorite:")
        if item.get("triage") == config.TRIAGE_REPAIR:
            st.badge("Needs repair", color="orange")
        if st.button("View book", key=f"{key}_{item['listing_id']}", width="stretch"):
            go("book", listing=item["listing_id"])


def card_grid(items: list[dict], key: str) -> None:
    row = st.container(horizontal=True, gap="small")
    with row:
        for item in items:
            listing_card(item, key)


def sim_label() -> None:
    st.info(config.SIM_LABEL, icon=":material/science:")


def timeline(order: dict) -> None:
    states = services.TIMELINE
    current = order["status"]
    reached = {h["to_status"] for h in order.get("history", [])}
    parts = []
    for s in states:
        name = services.STATUS_TEXT[s].replace(" - waiting for simulated payment", "")
        if s == current:
            parts.append(f":green-background[**{name}**]")
        elif s in reached:
            parts.append(f":green[{name}]")
        else:
            parts.append(f":gray[{name}]")
    st.markdown("  >  ".join(parts))
    if current not in states:
        st.markdown(f"Status: **{services.STATUS_TEXT.get(current, current)}**")


def impact_strip() -> None:
    imp = services.get_impact()
    with st.container(horizontal=True, gap="medium"):
        st.metric("Books recirculated", f"{imp['books_recirculated']:,}")
        st.metric("Naira saved by buyers", rules.naira(imp["naira_saved"]))
        st.metric("Paper recycled (weighed)", f"{imp['kg_recycled_weighed']:,.1f} kg")
        st.metric("CO2 avoided (estimate)", f"{imp['co2_avoided_kg_est']:,.1f} kg")
    st.caption(data_footnote())


def data_footnote() -> str:
    """FR-41 footnote, plus which dataset the numbers come from."""
    if db.data_mode() == "pilot":
        return (f"Pilot activity only, since {fmt_date(db.data_since())}. Savings compare with "
                "seed reference prices for new copies. CO2 is a modelled estimate, not a "
                "measurement.")
    return config.IMPACT_FOOTNOTE + " Sample demo data."


def points_footer() -> None:
    st.caption("Loop Points have no cash value. They cannot be transferred, gifted or "
               "withdrawn. Points expire 12 months after you earn them.")
