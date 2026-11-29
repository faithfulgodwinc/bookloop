"""Page 0 - Sign in / Sign up (never the entry page). Returns the user where they were."""
import streamlit as st

from app import components as ui

user = ui.current_user()
if user:
    target = st.session_state.pop("return_to", None)
    if target and target[0] not in ("signin", ""):
        key = next((k for k, v in ui.PAGE_FILES.items() if v.endswith(f"/{target[0]}.py")),
                   None)
        if key:
            ui.go(key, **target[1])
    ui.go("home")

st.header("Sign in to BookLoop")
st.caption("Browsing is open to everyone. You only need an account to buy, sell, recycle or "
           "use points.")
ui.auth_prompt(None, "signin_page")
