"""Reset Demo from the command line (same as the Admin page button, FR-48).

    python scripts/reset_demo.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, services  # noqa: E402

t0 = time.time()
db.reset_demo()
imp = services.get_impact()
print(f"Demo data restored in {time.time() - t0:.1f}s")
for k, v in imp.items():
    if k != "labels":
        print(f"  {k}: {v}")
