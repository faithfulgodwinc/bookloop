"""Page 8 - Leaderboard + Points (FR-33 to FR-35)."""
import streamlit as st

from app import components as ui
from app import config, services

user = ui.current_user()
st.header("Points and leaderboard")

if user:
    bal = services.points_balance(user["user_id"])
    nxt = config.POINTS_VOUCHER_COST - (bal % config.POINTS_VOUCHER_COST)
    with st.container(horizontal=True, gap="medium"):
        st.metric("Your Loop Points", bal, border=True)
        st.metric("Vouchers you can use", bal // config.POINTS_VOUCHER_COST, border=True,
                  help="100 points = ₦100 off a future purchase (max 20% of its price)")
    st.progress(min(1.0, (bal % config.POINTS_VOUCHER_COST) / config.POINTS_VOUCHER_COST),
                text=f"{nxt} points to your next ₦100 voucher")
    if bal >= config.POINTS_FEE_WAIVER:
        st.badge("Pickup fee waiver unlocked (250 points)", color="green",
                 icon=":material/workspace_premium:")
    st.caption("Use vouchers when you confirm a purchase on a book page.")
else:
    if st.button("Sign in to see your points", icon=":material/login:"):
        st.session_state.intent = {"action": "points"}
    if (st.session_state.get("intent") or {}).get("action") == "points":
        ui.auth_prompt("claim and spend Loop Points", "pts_auth")

st.subheader("How to earn", divider="green")
st.table([
    {"When": "A book you sold completes", "Points": f"+{config.POINTS_SALE}"},
    {"When": "A used book you bought completes", "Points": f"+{config.POINTS_BUY}"},
    {"When": "You donate a Repair-band book", "Points": f"+{config.POINTS_DONATE}"},
    {"When": "A book you recycled is weighed", "Points": f"+{config.POINTS_RECYCLE_PER_BOOK} "
                                                          "(up to 500 a month)"},
    {"When": "Your first listing ever", "Points": f"+{config.POINTS_FIRST_LISTING}"},
])
st.caption("Points post only when an order completes or a pickup is weighed - never on listing "
           "or reservation.")

st.subheader("Leaderboards", divider="green")
period = st.segmented_control("Period", ["This term", "All time"], default="This term",
                              required=True, key="lb_period")
tabs = st.tabs(["Students in my school", "Students in my state", "Schools by kg recycled"])
viewer = dict(user) if user else {}
for tab, kind in zip(tabs, ["Students in my school", "Students in my state",
                            "Schools by kg recycled"]):
    with tab:
        if not user and kind == "Students in my school":
            schools = services.list_schools()
            if schools:
                sname = st.selectbox("School", [s["name"] for s in schools], key="lb_school")
                viewer = {"school_id": next(s["school_id"] for s in schools
                                            if s["name"] == sname)}
            else:
                viewer = {"school_id": -1}
                st.caption("No schools have joined yet.")
        if not user and kind == "Students in my state":
            viewer = {"state": st.selectbox("State", config.STATES, key="lb_state")}
        board = services.leaderboard(kind, period, viewer or None)
        unit = "kg" if kind.startswith("Schools") else "points"
        st.dataframe([{"Rank": r["rank"], "Name": r["name"], "School / state": r["detail"],
                       unit.capitalize(): r["score"]} for r in board["top"]], hide_index=True)
        if board["me"] and board["me"]["rank"] > 10:
            st.caption(f"Your rank: {board['me']['rank']} of {board['total']} "
                       f"({board['me']['score']} {unit})")
        elif board["me"]:
            st.caption(f"Your rank: {board['me']['rank']} of {board['total']}")
st.caption("Students appear by first name and last initial only.")
ui.points_footer()
