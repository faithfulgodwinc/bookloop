"""BookLoop - entry point, navigation and header.

Run: streamlit run app.py
The app opens on Home for everyone, signed in or not (FR-65). There is no login wall.
"""
import logging
from pathlib import Path

import streamlit as st

from app import components as ui
from app import config, db, services

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

st.set_page_config(page_title="BookLoop", page_icon=":material/menu_book:", layout="wide",
                   initial_sidebar_state="auto")


@st.cache_resource
def _bootstrap() -> bool:
    """First run builds the DB from the seed CSVs automatically (Section 8.6)."""
    db.init_db()
    return True


_bootstrap()
if not db.db_ready():  # e.g. the DB file was deleted while running
    db.init_db()
ui.init_state()
try:
    services.run_maintenance()
except Exception:  # noqa: BLE001 - maintenance must never block a page
    logging.getLogger("bookloop").exception("Maintenance failed")

user = ui.current_user()
role = user["role"] if user else None


def page(key, title, icon, visible=True, default=False):
    return st.Page(ui.PAGE_FILES[key], title=title, icon=icon, default=default,
                   url_path=None if default else Path(ui.PAGE_FILES[key]).stem,
                   visibility="visible" if visible else "hidden")


admin_title = {"sponsor": "Sponsor", "recycler": "Pickups"}.get(role, "Admin")
pages = {
    "": [
        page("home", "Home", ":material/home:", default=True),
        page("search", "Find a book", ":material/search:"),
        page("sell", "Sell a book", ":material/sell:"),
        page("recycle", "Recycle", ":material/recycling:"),
        page("impact", "Impact and forecast", ":material/monitoring:"),
        page("leaderboard", "Points and leaderboard", ":material/leaderboard:"),
    ],
    "Your account": [
        page("my_books", "My books", ":material/library_books:", visible=bool(user)),
        page("profile", "Profile", ":material/person:", visible=bool(user)),
        page("school_admin", "Pickup point desk", ":material/storefront:",
             visible=role in ("school_admin", "platform_admin")
             or bool(user and services.managed_points(user))),
        page("admin", admin_title, ":material/admin_panel_settings:",
             visible=role in ("platform_admin", "sponsor", "recycler")),
        page("book", "Book", ":material/menu_book:", visible=False),
        page("checkout", "Simulated checkout", ":material/shopping_cart:", visible=False),
        page("signin", "Sign in", ":material/login:", visible=False),
    ],
}
current = st.navigation(pages, position="sidebar", expanded=True)

# ---- Header: wordmark, demo label, notifications, sign in / out --------------------
with st.container(horizontal=True, vertical_alignment="center", gap="small"):
    st.markdown("### :green[BookLoop]")
    st.space("stretch")
    if db.data_mode() == "demo":
        st.badge("Sample data", color="gray", icon=":material/dataset:")
    if user:
        if user.get("is_demo"):
            st.badge("Demo account", color="gray", icon=":material/science:")
        unread = services.unread_count(user["user_id"])
        with st.popover(f"{unread}" if unread else "", icon=":material/notifications:",
                        help="Notifications"):
            items = services.notifications_for(user["user_id"])
            if not items:
                st.caption("No notifications yet.")
            for n in items[:50]:
                st.markdown(f"{'**' if not n['is_read'] else ''}{n['message']}"
                            f"{'**' if not n['is_read'] else ''}")
                st.caption(ui.fmt_date(n["created_at"], with_time=True))
            if unread and st.button("Mark all as read", key="hdr_read"):
                services.mark_read(user["user_id"])
                st.rerun()
        st.caption(services.display_name(user) if role == "student" else user["full_name"])
        if st.button("Sign out", key="hdr_signout"):
            ui.sign_out()
            st.rerun()
    elif current.url_path != "signin":
        if st.button("Sign in", key="hdr_signin"):
            st.session_state.return_to = (current.url_path, dict(st.query_params))
            ui.go("signin")
        if st.button("Create account", key="hdr_signup", type="primary"):
            st.session_state.return_to = (current.url_path, dict(st.query_params))
            ui.go("signin", tab="new")

ui.show_flash()
try:
    current.run()
except services.ServiceError as exc:
    st.error(str(exc), icon=":material/error:")
except Exception:  # noqa: BLE001 - NFR-29: never a stack trace
    logging.getLogger("bookloop").exception("Page failed")
    st.error(config.GENERIC_ERROR, icon=":material/error:")
    if st.button("Back to Home"):
        ui.go("home")
