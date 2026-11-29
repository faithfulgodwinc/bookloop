"""Hour 2 gate: counts 200/8/6/30/120 and the Appendix E baseline reconcile.

    python scripts/verify_seed.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, services  # noqa: E402

APPENDIX_E = {"books_recirculated": 85, "books_recycled": 540, "naira_saved": 312400,
              "kg_recycled_weighed": 243.0, "kg_kept_in_use_est": 38.3,
              "co2_avoided_kg_est": 506.3, "girls_first_reservations": 31,
              "sponsor_funded_books": 9, "active_schools": 8, "live_listings": 120}

db.init_db(force=True, mode="demo")
with db.connect() as conn:
    counts = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("Books", "Schools", "Recyclers", "Users")]
    live = conn.execute("SELECT COUNT(*) FROM Listings WHERE status='live'").fetchone()[0]
print("Counts:", "/".join(str(c) for c in counts + [live]))
imp = services.get_impact()
ok = counts == [200, 8, 6, 30] and live == 120
for k, v in APPENDIX_E.items():
    status = "OK" if imp[k] == v else "MISMATCH"
    ok &= imp[k] == v
    print(f"  {k}: {imp[k]} (Appendix E {v}) {status}")
print("GATE PASS" if ok else "GATE FAIL")
sys.exit(0 if ok else 1)
