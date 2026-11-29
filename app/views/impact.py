"""Page 7 - Impact Dashboard (FR-41) with the Demand Forecast grid below it (FR-40)."""
import pandas as pd
import streamlit as st

from app import components as ui
from app import config, rules, services

imp = services.get_impact()
st.header("Impact")
st.caption("Live totals computed from completed orders and weighed recycle pickups.")

with st.container(horizontal=True, gap="medium"):
    st.metric("Books recirculated", f"{imp['books_recirculated']:,}", border=True,
              help="Completed sales" + (f", including {imp['donations_completed']} donations"
                                         if imp["donations_completed"] else ""))
    st.metric("Naira saved by buyers", rules.naira(imp["naira_saved"]), border=True,
              help="Sum of (new price - price paid). New-copy prices are seed reference prices.")
    st.metric("kg recycled (weighed)", f"{imp['kg_recycled_weighed']:,.1f} kg", border=True)
    st.metric("kg kept in use (estimated)", f"{imp['kg_kept_in_use_est']:,.1f} kg", border=True,
              help="Completed sales x book weight (0.45 kg default).")
    st.metric("CO2 avoided (modelled estimate)", f"{imp['co2_avoided_kg_est']:,.1f} kg CO2e",
              border=True)
st.caption(config.CO2_METHOD)

with st.container(horizontal=True, gap="medium"):
    st.metric("Books recycled", f"{imp['books_recycled']:,}")
    st.metric("Girls First reservations", imp["girls_first_reservations"],
              help=f"Including {imp['sponsor_funded_books']} sponsor-funded books")
    st.metric("Sponsor-funded books", imp["sponsor_funded_books"])
    st.metric("Active schools", imp["active_schools"])

b = services.impact_breakdowns()
c1, c2 = st.columns(2)
with c1:
    st.markdown("**Books recirculated by state**")
    if b["by_state"]:
        st.bar_chart(pd.DataFrame(b["by_state"]), x="state", y="books", x_label="State",
                     y_label="Books", color="#166534", height=260, sort="-books")
    st.markdown("**Paper recycled by cluster (weighed kg)**")
    if b["by_cluster"]:
        st.bar_chart(pd.DataFrame(b["by_cluster"]), x="cluster", y="kg", x_label="Cluster",
                     y_label="kg", color="#166534", height=260)
with c2:
    st.markdown("**Naira saved by subject**")
    if b["by_subject"]:
        st.bar_chart(pd.DataFrame(b["by_subject"]).head(10), x="subject", y="naira_saved",
                     x_label="Subject", y_label="Naira saved", color="#166534", height=300,
                     horizontal=True, sort="-naira_saved")
    st.markdown("**Listings by triage band**")
    st.table({row["triage"]: row["n"] for row in b["triage"]})

st.caption(ui.data_footnote())
st.caption(f"Last updated {ui.fmt_date(services.snapshot_impact(), with_time=True)} WAT.")

# ---- Demand Forecast (FR-40) ------------------------------------------------------
st.header("Demand forecast")
fc = services.get_forecast()
st.caption("Predicted demand for used books next term, by state and subject group. Used to "
           "decide where books are needed most and which listings open as Girls First.")
cells = fc["cells"]
grid = pd.DataFrame([{"State": c["state"], "Subject group": c["group"],
                      "Cell": f"{c['label']} ({c['needed']})"} for c in cells]).pivot(
    index="State", columns="Subject group", values="Cell")[config.SUBJECT_GROUP_ORDER]
grid = grid.reindex(config.STATES)


def _colour(v: str) -> str:
    if v.startswith("High"):
        return "background-color: #166534; color: #FFFFFF"
    if v.startswith("Medium"):
        return "background-color: #BBF7D0; color: #1A1A1A"
    return "background-color: #F0FDF4; color: #1A1A1A"


st.dataframe(grid.style.map(_colour))
st.caption("Each cell: demand level (listings needed next term). Colour is a guide; the label "
           "always carries the meaning.")

with st.container(border=True):
    st.markdown("**Why?**")
    c1, c2 = st.columns(2)
    s = c1.selectbox("State", config.STATES, key="why_state")
    g = c2.selectbox("Subject group", config.SUBJECT_GROUP_ORDER, key="why_group")
    cell = next(c for c in cells if c["state"] == s and c["group"] == g)
    st.markdown(f"**{cell['label']} demand** - about **{cell['needed']}** more used copies needed "
                f"next term ({cell['live_listings']} live now, {cell['completed_orders']} recent "
                "orders).")
    for dr in cell["drivers"]:
        st.markdown(f"- {dr}")

ctx = fc["context"]
st.caption(("Model-based forecast (ML-01, Random Forest)." if fc["source"] == "model"
            else "Rule-based forecast.") + f" Dataset context: {ctx['source']}. "
           "A demo model on seed data, not a national forecast.")
