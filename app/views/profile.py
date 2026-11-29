"""Profile (FR-04, FR-58, FR-68). Verified status, rating and points are read-only."""
import streamlit as st

from app import components as ui
from app import config, location, services

user = ui.require_user("open your profile", "profile_auth")
if not user:
    st.stop()

st.header("Profile")
with st.container(horizontal=True, gap="medium"):
    st.metric("Loop Points", services.points_balance(user["user_id"]), border=True)
    st.metric("Rating", f"{user['rating_avg']:.1f}" if user["rating_count"] else "No ratings",
              help=f"{user['rating_count']} ratings", border=True)
st.markdown(f"**{services.badge_text(user)}**")
if user["status"] == "badge_rejected":
    st.caption(f"Reason: {user.get('badge_reason') or 'not given'}. You can still list, buy and "
               "recycle.")
    if st.button("Ask for the badge again"):
        try:
            services.reapply_badge(user)
            st.rerun()
        except services.ServiceError as exc:
            st.error(str(exc))

schools = services.list_schools()
names = [s["name"] for s in schools]
with st.form("profile"):
    name = st.text_input("Full name", value=user["full_name"])
    idx = next((i for i, s in enumerate(schools) if s["school_id"] == user.get("school_id")), None)
    school = st.selectbox("School", names, index=idx, placeholder="Not set")
    cls = st.selectbox("Class", config.CLASS_LEVELS,
                       index=config.CLASS_LEVELS.index(user["class_level"])
                       if user.get("class_level") in config.CLASS_LEVELS else None,
                       placeholder="Not set") if user["role"] == "student" else None
    phone = st.text_input("Phone (optional, never shown to other users)",
                          value=user.get("phone") or "")
    st.markdown("**My area (used when no school is set)**")
    states = list(location.LGAS)
    hs = st.selectbox("State", states, index=states.index(user["home_state"])
                      if user.get("home_state") in states else None, placeholder="Not set")
    lgas = list(location.LGAS.get(hs or "", {}))
    hl = st.selectbox("LGA", lgas, index=lgas.index(user["home_lga"])
                      if user.get("home_lga") in lgas else None, placeholder="Not set")
    payout_note = st.text_input("Payout details (optional)", value=user.get("payout_note") or "",
                                help="Not needed for the prototype. Simulated payouts need no "
                                     "bank details, and we never ask for card or bank PINs.")
    if st.form_submit_button("Save profile", type="primary"):
        sch = next((s for s in schools if s["name"] == school), None)
        services.update_profile(user["user_id"], full_name=name,
                                school_id=sch["school_id"] if sch else None,
                                class_level=cls, phone=phone, home_state=hs, home_lga=hl,
                                state=(sch or {}).get("state") or hs or user["state"],
                                payout_note=payout_note)
        ui.flash("Profile saved.")
        st.rerun()

with st.expander("Add a school or community pickup point", expanded=not user.get("school_id")):
    ui.add_school_form("profile_add_school", user)

st.subheader("Location", divider="green")
st.caption("Distances use your school first, then a saved browser location, then your area. "
           "Browser location is rounded to about 100 m and never shown to anyone.")
if user.get("saved_lat") is not None:
    st.caption("A browser location is saved to your profile.")
    if st.button("Remove saved location"):
        services.update_profile(user["user_id"], saved_lat=None, saved_lon=None)
        st.rerun()
got = ui.browser_location_button("profile_browser")
if got:
    services.update_profile(user["user_id"], saved_lat=got["lat"], saved_lon=got["lon"])
    ui.flash("Location saved (rounded to about 100 m).")
    st.rerun()

st.subheader("Email", divider="green")
with st.form("email"):
    new_email = st.text_input("Email (your sign-in ID)", value=user["email"] or "")
    if st.form_submit_button("Change email"):
        try:
            ui.flash(services.change_email(user["user_id"], new_email))
            st.rerun()
        except services.ServiceError as exc:
            st.error(str(exc))

if st.button("Sign out", icon=":material/logout:"):
    ui.sign_out()
    ui.go("home")
