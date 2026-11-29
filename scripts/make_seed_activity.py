"""Generate seed schools, recyclers, users, listings and history (SRS 5.6, 5.7, Appendix E).

Deterministic: random seed 42. Run after make_seed_books.py:
    python scripts/make_seed_activity.py
Every value is demo seed data. Coordinates are approximate locality coordinates.
"""
from __future__ import annotations

import csv
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config, ml_explain, rules  # noqa: E402
from app.services import hash_password  # noqa: E402

rnd = random.Random(42)
DATA = config.DATA_DIR
CURRENT_YEAR = 2026

TARGET_NAIRA_SAVED = 312_400
TARGET_WEIGHED_KG = 243.0
HISTORY_ORDERS = 85
GF_HISTORY = 31
SPONSORED_HISTORY = 9

SCHOOLS = [
    # id, name, state, lga, cluster, pickup label, lat, lon
    (1, "Demo Secondary School, Ikeja", "Lagos", "Ikeja", "Lagos-Mainland", "Library entrance",
     6.6018, 3.3515),
    (2, "Demo Girls' College, Agidingbi", "Lagos", "Ikeja", "Lagos-Mainland",
     "Main gate security post", 6.6195, 3.3655),
    (3, "Demo Grammar School, Lagos Island", "Lagos", "Lagos Island", "Lagos-Island",
     "Staff room reception", 6.4541, 3.3947),
    (4, "Demo Secondary School, Nassarawa", "Kano", "Nassarawa", "Kano-City",
     "Library entrance", 12.0000, 8.5500),
    (5, "Demo Model School, Fagge", "Kano", "Fagge", "Kano-City", "Bursar's office", 12.0050,
     8.5180),
    (6, "Demo Comprehensive School, Port Harcourt", "Rivers", "Port Harcourt", "Port Harcourt",
     "Library entrance", 4.8156, 7.0498),
    (7, "Demo Secondary School, Garki", "FCT", "Abuja Municipal", "Abuja", "Main gate",
     9.0333, 7.4833),
    (8, "Demo Primary and Secondary School, Owerri", "Imo", "Owerri Municipal", "Owerri",
     "Library entrance", 5.4836, 7.0333),
]
SCHOOL = {s[0]: s for s in SCHOOLS}
CLUSTER_SCHOOLS: dict[str, list[int]] = {}
for s in SCHOOLS:
    CLUSTER_SCHOOLS.setdefault(s[4], []).append(s[0])

RECYCLERS = [
    (1, "GreenPaper Recyclers Ltd", "Bisi Lawal", "Lagos", ["Lagos-Mainland", "Lagos-Island"],
     80, 6.5800, 3.3700, 6),
    (2, "Lagoon Paper Recovery", "Kunle Bakare", "Lagos", ["Lagos-Island", "Lagos-Mainland"],
     75, 6.4700, 3.4000, None),
    (3, "Sahel Fibre Recyclers", "Aminu Bello", "Kano", ["Kano-City"], 70, 12.0200, 8.5300, 30),
    (4, "Garden City Paper Co", "Ibiye George", "Rivers", ["Port Harcourt"], 85, 4.8300,
     7.0200, None),
    (5, "Capital Paper Recovery", "Hauwa Musa", "FCT", ["Abuja"], 95, 9.0600, 7.4700, None),
    (6, "Heartland Recycling", "Obinna Nwosu", "Imo", ["Owerri"], 90, 5.4900, 7.0400, None),
]
CLUSTER_RECYCLER = {"Lagos-Mainland": 1, "Lagos-Island": 2, "Kano-City": 3,
                    "Port Harcourt": 4, "Abuja": 5, "Owerri": 6}

# user_id, full_name, role, email, school, class, gender, status, is_demo
USERS = [
    (1, "Adaeze Okonkwo", "student", "adaeze", 2, "SSS 2", "female", "badge_verified", 1),
    (2, "Tunde Adeyemi", "student", "tunde", 1, "SSS 3", "male", "badge_verified", 1),
    (3, "Musa Ibrahim", "student", "musa", 4, "JSS 3", "male", "badge_verified", 0),
    (4, "Chiamaka Eze", "student", "chiamaka", 8, "Primary 6", "female", "badge_verified", 0),
    (5, "Emeka Okafor", "school_admin", "okafor", 1, None, "male", "badge_verified", 1),
    (6, "Bisi Lawal", "recycler", "greenpaper", None, None, "female", "badge_verified", 1),
    (7, "BookLoop Admin", "platform_admin", "admin", None, None, "prefer_not_to_say",
     "badge_verified", 1),
    (8, "Demo Sponsor Foundation", "sponsor", "sponsor", None, None, "prefer_not_to_say",
     "badge_verified", 1),
    (9, "Kemi Balogun", "student", "kemi", 1, "SSS 1", "female", "badge_pending", 0),
    (10, "Ifeanyi Obi", "student", "ifeanyi", 1, "JSS 2", "male", "badge_pending", 0),
    (11, "Zainab Yusuf", "student", "zainab", 1, "SSS 2", "female", "badge_verified", 0),
    (12, "Funmi Ajayi", "student", "funmi", 2, "SSS 1", "female", "badge_verified", 0),
    (13, "Halima Sani", "student", "halima", 2, "JSS 3", "female", "badge_verified", 0),
    (14, "Ngozi Okeke", "student", "ngozi", 2, "SSS 3", "female", "badge_verified", 0),
    (15, "Segun Bello", "student", "segun", 3, "SSS 2", "male", "badge_verified", 0),
    (16, "Amaka Nwankwo", "student", "amaka", 3, "SSS 3", "female", "badge_verified", 0),
    (17, "Yemi Oladipo", "student", "yemi", 3, "JSS 1", "male", "badge_verified", 0),
    (18, "Bola Adewale", "student", "bola", 3, "Primary 6", "female", "badge_pending", 0),
    (19, "Aisha Garba", "student", "aisha", 4, "SSS 2", "female", "badge_verified", 0),
    (20, "Sani Abdullahi", "student", "sani", 4, "SSS 1", "male", "badge_verified", 0),
    (21, "Fatima Lawan", "student", "fatima", 5, "JSS 2", "female", "badge_verified", 0),
    (22, "Tamuno Briggs", "student", "tamuno", 6, "SSS 3", "male", "badge_verified", 0),
    (23, "Blessing Amadi", "student", "blessing", 6, "SSS 2", "female", "badge_verified", 0),
    (24, "David Okon", "student", "david", 7, "SSS 3", "male", "badge_verified", 0),
    (25, "Hadiza Umar", "student", "hadiza", 7, "JSS 3", "female", "badge_verified", 0),
    (26, "Chidi Nnadi", "student", "chidi", 8, "JSS 1", "male", "badge_verified", 0),
    (27, "Garba Danjuma", "school_admin", "garba.admin", 4, None, "male", "badge_verified", 0),
    (28, "Ebi Tonye", "school_admin", "ebi.admin", 6, None, "female", "badge_verified", 0),
    (29, "Ruth Adamu", "school_admin", "ruth.admin", 7, None, "female", "badge_verified", 0),
    (30, "Aminu Bello", "recycler", "sahel", None, None, "male", "badge_verified", 0),
]
SCHOOL_ADMINS = {1: 5, 4: 27, 6: 28, 7: 29}
STUDENTS = [u for u in USERS if u[2] == "student"]
STUDENTS_BY_SCHOOL: dict[int, list[int]] = {}
for u in STUDENTS:
    STUDENTS_BY_SCHOOL.setdefault(u[4], []).append(u[0])
FEMALE = {u[0] for u in STUDENTS if u[6] == "female"}


def write_csv(name: str, rows: list[dict]) -> None:
    with open(DATA / name, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def answers_for(target: str) -> dict:
    while True:
        pts = {k: rnd.choice(opts)[1] for k, _q, opts in config.HEALTH_QUESTIONS}
        if rules.triage(sum(pts.values())) == target:
            return pts


def is_core(book: dict) -> bool:
    return book["subject"] in config.CORE_SUBJECTS or book["exam_tag"] in ("WAEC", "JAMB")


def main() -> None:
    books = list(csv.DictReader(open(DATA / "seed_books.csv", encoding="utf-8")))
    for b in books:
        b["book_id"] = int(b["book_id"])
        b["new_price_ngn"] = int(b["new_price_ngn"])
        b["edition_year"] = int(b["edition_year"])
    by_id = {b["book_id"]: b for b in books}

    # ---- schools / recyclers / users ------------------------------------------------
    write_csv("seed_schools.csv", [
        {"school_id": s[0], "name": s[1], "state": s[2], "lga": s[3], "cluster_id": s[4],
         "pickup_point_label": s[5], "pickup_hours": "Mon-Fri, 2-4 pm", "verified": 1,
         "admin_user_id": SCHOOL_ADMINS.get(s[0], ""), "lat": s[6], "lon": s[7]}
        for s in SCHOOLS])
    write_csv("seed_recyclers.csv", [
        {"recycler_id": r[0], "business_name": r[1], "contact_name": r[2], "phone": "",
         "state": r[3], "clusters_served": json.dumps(r[4]), "rate_per_kg_ngn": r[5],
         "verified": 1, "lat": r[6], "lon": r[7],
         "verification_note": "Seed recycler - verified for the demo",
         "user_id": r[8] or ""} for r in RECYCLERS])
    users_rows = []
    for u in USERS:
        school = SCHOOL.get(u[4])
        state = school[2] if school else ("Lagos" if u[0] in (6, 7, 8) else "Kano")
        users_rows.append({
            "user_id": u[0], "full_name": u[1], "role": u[2], "phone": "",
            "email": f"{u[3]}@demo.bookloop",
            "password_hash": hash_password("demo1234", salt=f"seed{u[0]:04d}"),
            "school_id": u[4] or "", "class_level": u[5] or "", "state": state,
            "home_lga": school[3] if school else "", "gender": u[6], "status": u[7],
            "is_demo": u[8], "created_days_ago": 200 - u[0]})
    write_csv("seed_users.csv", users_rows)

    # ---- live + recycle-routed listings -----------------------------------------
    listing_rows = []
    lagos_sellers = STUDENTS_BY_SCHOOL[1] + STUDENTS_BY_SCHOOL[2] + STUDENTS_BY_SCHOOL[3]
    other_sellers = [u[0] for u in STUDENTS if u[0] not in lagos_sellers]
    live_books = [1] + rnd.sample([b["book_id"] for b in books if b["book_id"] != 1], 119)
    triage_plan = ([config.TRIAGE_RESELL] * 85 + [config.TRIAGE_REPAIR] * 35)
    rnd.shuffle(triage_plan)
    gf_candidates = []
    school_of = {u[0]: u[4] for u in USERS}
    for i, book_id in enumerate(live_books):
        lid = 101 if book_id == 1 else (i if i < 101 else i + 1)
        book = by_id[book_id]
        if book_id == 1:
            seller, tri = 2, config.TRIAGE_RESELL
            pts = {"q_cover": 15, "q_spine": 15, "q_missing_pages": 20, "q_writing": 10,
                   "q_water": 20, "q_readable": 15}
        else:
            seller = rnd.choice(lagos_sellers) if rnd.random() < 0.6 else rnd.choice(
                other_sellers)
            tri = triage_plan[i]
            pts = answers_for(tri)
        score = sum(pts.values())
        school_id = school_of[seller]
        state = SCHOOL[school_id][2]
        demand = "High" if is_core(book) and state == "Lagos" else "Medium"
        price = rules.rule_price(book["new_price_ngn"], score, book["edition_year"],
                                 CURRENT_YEAR)
        if book_id == 1:
            price = 3400  # Appendix C worked example
        reasons = ml_explain.price_reasons(score, demand, book["class_level"],
                                           book["subject"], state, book["edition_year"],
                                           CURRENT_YEAR)
        row = {"listing_id": lid, "book_id": book_id, "seller_id": seller,
               "school_id": school_id, "pickup_school_id": school_id,
               "photo_paths": json.dumps([book["cover_path"]]), **pts, "health_score": score,
               "triage": tri, "predicted_price_ngn": price, "price_reasons": json.dumps(reasons),
               "asking_price_ngn": price, "status": "live", "girls_first_hours_left": "",
               "created_days_ago": rnd.randint(1, 40), "created_hour": rnd.randint(0, 12)}
        listing_rows.append(row)
        if tri == config.TRIAGE_RESELL and is_core(book):
            gf_candidates.append(row)
    # At least 15 live listings in a Girls First window (Section 5.6): 16, plus listing 101.
    lagos_first = sorted(gf_candidates, key=lambda r: (SCHOOL[r["school_id"]][2] != "Lagos",
                                                      r["listing_id"]))
    chosen = [r for r in lagos_first if r["listing_id"] == 101] + \
        [r for r in lagos_first if r["listing_id"] != 101][:15]
    for r in chosen:
        r["girls_first_hours_left"] = 24
        r["created_days_ago"] = 1
    assert len(chosen) >= 15

    # 21 recycle-routed copies (not listed for sale), pooled at their cluster
    recycle_plan = (["Lagos-Mainland"] * 10 + ["Lagos-Island"] * 4 + ["Kano-City"] * 3
                    + ["Port Harcourt"] * 2 + ["Abuja"] + ["Owerri"])
    unlisted = [b["book_id"] for b in books if b["book_id"] not in live_books]
    rnd.shuffle(unlisted)
    routed = []
    for j, cluster in enumerate(recycle_plan):
        school_id = rnd.choice(CLUSTER_SCHOOLS[cluster])
        seller = rnd.choice(STUDENTS_BY_SCHOOL[school_id])
        book = by_id[unlisted[j]]
        pts = answers_for(config.TRIAGE_RECYCLE)
        row = {"listing_id": 121 + j, "book_id": book["book_id"], "seller_id": seller,
               "school_id": school_id, "pickup_school_id": school_id,
               "photo_paths": json.dumps([book["cover_path"]]), **pts,
               "health_score": sum(pts.values()), "triage": config.TRIAGE_RECYCLE,
               "predicted_price_ngn": "", "price_reasons": "[]", "asking_price_ngn": "",
               "status": "recycle_routed", "girls_first_hours_left": "",
               "created_days_ago": rnd.randint(2, 9), "created_hour": 9}
        listing_rows.append(row)
        routed.append((row, cluster))

    # ---- history: 85 completed orders (Appendix E) --------------------------------
    by_level = {lv: sorted([b for b in books if b["level"] == lv],
                           key=lambda b: -b["new_price_ngn"]) for lv in
                ("primary", "jss", "sss", "exam")}
    # 25 primary (0.35 kg) + 35 JSS (0.45) + 25 SSS/exam (0.55) = 38.25 kg kept in use
    hist_books = (by_level["primary"][:25] + by_level["jss"][:35]
                  + (by_level["sss"][:13] + by_level["exam"][:12]))
    rnd.shuffle(hist_books)
    # Girls First history orders need a core subject or exam tag book
    hist_books.sort(key=lambda b: not is_core(b))
    plan = []
    for k, b in enumerate(hist_books):
        plan.append({"book": b, "gf": k < GF_HISTORY, "sponsor": k < SPONSORED_HISTORY})
    assert all(is_core(p["book"]) for p in plan if p["gf"]), "not enough core history books"
    for p in plan:
        lo, hi = rules.price_band(p["book"]["new_price_ngn"], config.TRIAGE_RESELL)
        p["lo"], p["hi"] = lo, hi
        p["price"] = lo  # start at the cheapest fair price, then raise to hit the target
    saving = sum(p["book"]["new_price_ngn"] - p["price"] for p in plan)
    diff = saving - TARGET_NAIRA_SAVED
    assert diff >= 0 and diff % 50 == 0, f"cannot reach target saving (diff {diff})"
    k = 0
    while diff > 0:
        p = plan[k % len(plan)]
        if p["price"] + 50 <= p["hi"]:
            p["price"] += 50
            diff -= 50
        k += 1
    assert sum(p["book"]["new_price_ngn"] - p["price"] for p in plan) == TARGET_NAIRA_SAVED

    all_students = [u[0] for u in STUDENTS]
    hist_orders, hist_listing_id = [], 142
    for n, p in enumerate(plan):
        seller = rnd.choice(all_students)
        pool = sorted(FEMALE) if p["gf"] else all_students
        buyer = rnd.choice([u for u in pool if u != seller])
        school_id = school_of[seller]
        b = p["book"]
        pts = answers_for(config.TRIAGE_RESELL)
        listing_rows.append({
            "listing_id": hist_listing_id, "book_id": b["book_id"], "seller_id": seller,
            "school_id": school_id, "pickup_school_id": school_id,
            "photo_paths": json.dumps([b["cover_path"]]), **pts,
            "health_score": sum(pts.values()), "triage": config.TRIAGE_RESELL,
            "predicted_price_ngn": p["price"], "price_reasons": "[]",
            "asking_price_ngn": p["price"], "status": "sold", "girls_first_hours_left": "",
            "created_days_ago": 160, "created_hour": 9})
        split = rules.split_price(p["price"])
        hist_orders.append({
            "order_id": n + 1, "listing_id": hist_listing_id, "buyer_id": buyer,
            "seller_id": seller, "price_ngn": p["price"],
            "commission_ngn": split["commission_ngn"], "sponsor_funded": int(p["sponsor"]),
            "girls_first_reservation": int(p["gf"]), "pickup_school_id": school_id,
            "pickup_code": f"{rnd.randint(0, 9999):04d}", "days_ago": rnd.randint(8, 150)})
        hist_listing_id += 1
    write_csv("seed_listings.csv", listing_rows)
    write_csv("seed_history_orders.csv", hist_orders)

    # ---- history: 12 weighed recycle pickups, 540 books, 243.0 kg -----------------
    clusters = list(CLUSTER_RECYCLER)
    offsets = [rnd.choice([-0.8, -0.5, -0.3, 0.3, 0.5, 0.8]) for _ in range(11)]
    offsets.append(-round(sum(offsets), 1))
    pickups, items = [], []
    pid = 0
    for c_i, cluster in enumerate(clusters):
        for rep in range(2):
            pid += 1
            n_items = 45
            actual = round(20.25 + offsets[pid - 1], 2)
            rate = RECYCLERS[CLUSTER_RECYCLER[cluster] - 1][5]
            est = round(n_items * config.BOOK_EST_WEIGHT_KG, 2)
            days_ago = 30 + rep * 60 + c_i * 3
            status = "weighed" if (rep == 0 and c_i in (0, 3)) else "paid"
            paid = int(rules.round_half_up(actual * rate)) if status == "paid" else ""
            pickups.append({
                "pickup_id": pid, "cluster_id": cluster,
                "recycler_id": CLUSTER_RECYCLER[cluster],
                "school_id": CLUSTER_SCHOOLS[cluster][0], "status": status,
                "scheduled_days_ago": days_ago, "est_kg": est, "actual_kg": actual,
                "quote_ngn": int(rules.round_half_up(est * rate)), "paid_ngn": paid,
                "payment_reference": f"BL-SIM-RCY-SEED-{pid:03d}" if paid != "" else "",
                "is_seed_history": 1, "days_ago": days_ago + 14})
            contributors = [s for sch in CLUSTER_SCHOOLS[cluster]
                            for s in STUDENTS_BY_SCHOOL.get(sch, [])]
            for m in range(n_items):
                items.append({"pickup_id": pid, "listing_id": "",
                              "book_id": rnd.choice(books)["book_id"],
                              "contributor_id": contributors[m % len(contributors)],
                              "est_kg": config.BOOK_EST_WEIGHT_KG,
                              "days_ago": days_ago + 1 + (m % 12)})
    assert abs(sum(p["actual_kg"] for p in pickups) - TARGET_WEIGHED_KG) < 1e-6
    assert len(items) == 540

    # ---- current pools (status pooled) -------------------------------------------
    pool_extra = {"Lagos-Mainland": 34, "Lagos-Island": 6, "Kano-City": 5, "Port Harcourt": 3,
                  "Abuja": 4, "Owerri": 2}
    pool_ids = {}
    for cluster in clusters:
        pid += 1
        pool_ids[cluster] = pid
        pickups.append({
            "pickup_id": pid, "cluster_id": cluster, "recycler_id": CLUSTER_RECYCLER[cluster],
            "school_id": CLUSTER_SCHOOLS[cluster][0], "status": "pooled",
            "scheduled_days_ago": "", "est_kg": 0, "actual_kg": "", "quote_ngn": "",
            "paid_ngn": "", "payment_reference": "", "is_seed_history": 0, "days_ago": 10})
    for row, cluster in routed:
        items.append({"pickup_id": pool_ids[cluster], "listing_id": row["listing_id"],
                      "book_id": row["book_id"], "contributor_id": row["seller_id"],
                      "est_kg": config.BOOK_EST_WEIGHT_KG,
                      "days_ago": row["created_days_ago"]})
    for cluster, n in pool_extra.items():
        contributors = [s for sch in CLUSTER_SCHOOLS[cluster]
                        for s in STUDENTS_BY_SCHOOL.get(sch, [])]
        for m in range(n):
            items.append({"pickup_id": pool_ids[cluster], "listing_id": "",
                          "book_id": rnd.choice(books)["book_id"],
                          "contributor_id": contributors[m % len(contributors)],
                          "est_kg": config.BOOK_EST_WEIGHT_KG,
                          "days_ago": 10 if cluster == "Lagos-Mainland" else rnd.randint(2, 9)})
    for p in pickups:
        if p["status"] == "pooled":
            n = sum(1 for it in items if it["pickup_id"] == p["pickup_id"])
            p["est_kg"] = round(n * config.BOOK_EST_WEIGHT_KG, 2)
    write_csv("seed_recycle_pickups.csv", pickups)
    write_csv("seed_recycle_items.csv", items)

    live = sum(1 for r in listing_rows if r["status"] == "live")
    print(f"books={len(books)} schools={len(SCHOOLS)} recyclers={len(RECYCLERS)} "
          f"users={len(USERS)} live_listings={live} gf_live={len(chosen)} "
          f"history_orders={len(hist_orders)} weighed_pickups=12 recycled_items=540")


if __name__ == "__main__":
    main()
