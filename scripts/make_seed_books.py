"""Generate data/seed_books.csv (200 rows, SRS 5.6 + Appendix C) and placeholder covers.

Deterministic: random seed 42. All prices are demo seed data (Section 5.1).
Run: python scripts/make_seed_books.py
"""
from __future__ import annotations

import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from app import config  # noqa: E402

rnd = random.Random(42)

# Appendix C - the first 12 rows are fixed.
APPENDIX_C = [
    ("New General Mathematics for SSS 1", "Mathematics", "SSS 1", "None", 7500),
    ("Comprehensive English Language for Schools and Colleges", "English Language", "SSS 2",
     "WAEC", 6800),
    ("Modern Biology for Senior Secondary Schools", "Biology", "SSS 3", "WAEC", 8500),
    ("New School Chemistry for Senior Secondary Schools", "Chemistry", "SSS 2", "None", 8000),
    ("New School Physics for Senior Secondary Schools", "Physics", "SSS 1", "None", 8200),
    ("JAMB Past Questions and Answers - Use of English", "English Language", "SSS 3", "JAMB",
     5500),
    ("WAEC Past Questions and Answers - Mathematics", "Mathematics", "SSS 3", "WAEC", 5000),
    ("Intensive English for Junior Secondary Schools Book 2", "English Language", "JSS 2",
     "None", 4200),
    ("Essential Mathematics for Junior Secondary Schools Book 3", "Mathematics", "JSS 3",
     "None", 4500),
    ("Basic Science and Technology for Primary Schools Book 5", "Basic Science", "Primary 5",
     "None", 3200),
    ("Quantitative Reasoning for Primary Schools Book 6", "Mathematics", "Primary 6", "None",
     3000),
    ("Exam Focus Literature in English", "Literature in English", "SSS 3", "WAEC", 4800),
]

# Widely used series names; publisher "Various (seed)" where uncertain. Never an ISBN.
PRIMARY_SERIES = [
    ("Primary English for Nigerian Schools", "English Language"),
    ("New Method Mathematics for Primary Schools", "Mathematics"),
    ("Basic Science and Technology for Primary Schools", "Basic Science"),
    ("Social Studies for Primary Schools", "Social Studies"),
    ("Civic Education for Primary Schools", "Civic Education"),
    ("Primary Agricultural Science", "Agricultural Science"),
    ("Computer Studies for Primary Schools", "Computer Studies"),
    ("Religious Studies for Primary Schools", "CRS/IRS"),
    ("Yoruba Akayege for Primary Schools", "Yoruba"),
    ("Hausa for Primary Schools", "Hausa"),
    ("Igbo Amaka for Primary Schools", "Igbo"),
    ("Basic Technology for Primary Schools", "Basic Technology"),
    ("Quantitative Reasoning for Primary Schools", "Mathematics"),
    ("Verbal Reasoning for Primary Schools", "English Language"),
    ("Primary Mathematics Workbook", "Mathematics"),
    ("Comprehension and Composition for Primary Schools", "English Language"),
    ("Basic Science Workbook for Primary Schools", "Basic Science"),
    ("Nigerian History for Primary Schools", "Social Studies"),
    ("Security Education for Primary Schools", "Civic Education"),
    ("Cultural and Creative Arts for Primary Schools", "Social Studies"),
    ("Phonics and Reading for Primary Schools", "English Language"),
]
JSS_SERIES = [
    ("Intensive English for Junior Secondary Schools", "English Language"),
    ("Essential Mathematics for Junior Secondary Schools", "Mathematics"),
    ("Basic Science for Junior Secondary Schools", "Basic Science"),
    ("Basic Technology for Junior Secondary Schools", "Basic Technology"),
    ("Social Studies for Junior Secondary Schools", "Social Studies"),
    ("Civic Education for Junior Secondary Schools", "Civic Education"),
    ("Agricultural Science for Junior Secondary Schools", "Agricultural Science"),
    ("Business Studies for Junior Secondary Schools", "Business Studies"),
    ("Computer Studies for Junior Secondary Schools", "Computer Studies"),
    ("Religious Studies for Junior Secondary Schools", "CRS/IRS"),
    ("Yoruba for Junior Secondary Schools", "Yoruba"),
    ("Hausa for Junior Secondary Schools", "Hausa"),
    ("Igbo for Junior Secondary Schools", "Igbo"),
    ("New Concept Mathematics for Junior Secondary Schools", "Mathematics"),
    ("Junior English Project", "English Language"),
    ("Cultural and Creative Arts for Junior Secondary Schools", "Social Studies"),
    ("Security Education for Junior Secondary Schools", "Civic Education"),
]
SSS_SERIES = {
    "Mathematics": "New General Mathematics for SSS",
    "English Language": "Comprehensive English Language for Schools and Colleges",
    "Biology": "Modern Biology for Senior Secondary Schools",
    "Chemistry": "New School Chemistry for Senior Secondary Schools",
    "Physics": "New School Physics for Senior Secondary Schools",
    "Further Mathematics": "Further Mathematics for Senior Secondary Schools",
    "Economics": "Comprehensive Economics for Senior Secondary Schools",
    "Government": "Comprehensive Government for Senior Secondary Schools",
    "Literature in English": "Literature in English for Senior Secondary Schools",
    "Agricultural Science": "Agricultural Science for Senior Secondary Schools",
    "Geography": "Certificate Physical and Human Geography",
    "Accounting": "Simplified and Amplified Financial Accounting",
    "Civic Education": "Civic Education for Senior Secondary Schools",
    "Computer Studies": "Computer Studies for Senior Secondary Schools",
    "CRS/IRS": "Christian and Islamic Religious Studies for SSS",
    "Yoruba": "Yoruba for Senior Secondary Schools",
    "Hausa": "Hausa for Senior Secondary Schools",
    "Igbo": "Igbo for Senior Secondary Schools",
}
EXAM_SUBJECTS = ["Use of English", "Mathematics", "Biology", "Chemistry", "Physics",
                 "Economics", "Government", "Literature in English", "Geography",
                 "Further Mathematics", "Agricultural Science", "Accounting", "CRS/IRS"]
SCIENCE = {"Biology", "Chemistry", "Physics", "Further Mathematics"}


def price(level: str, subject: str) -> int:
    if level == "primary":
        lo, hi = 2500, 4500
    elif level == "jss":
        lo, hi = 3500, 6000
    elif level == "exam":
        lo, hi = 4500, 7000
    else:
        lo, hi = 5000, 12000 if subject in SCIENCE else 10000
    return rnd.randrange(lo, hi + 1, 100)


def weight(level: str) -> float:
    return {"primary": 0.35, "jss": 0.45}.get(level, 0.55)


def build_rows() -> list[dict]:
    rows = []

    def add(title, subject, cls, exam, new_price, level, publisher="Various (seed)",
            year=None):
        rows.append({
            "book_id": len(rows) + 1, "title": title, "author": "Various (seed)",
            "subject": subject, "class_level": cls, "exam_tag": exam,
            "publisher": publisher, "edition_year": year or rnd.randint(2016, 2024),
            "isbn": f"SEED-{len(rows) + 1:03d}", "new_price_ngn": new_price,
            "est_weight_kg": weight(level), "price_source": "seed", "level": level})

    level_of = {"SSS 1": "sss", "SSS 2": "sss", "SSS 3": "sss", "JSS 2": "jss",
                "JSS 3": "jss", "Primary 5": "primary", "Primary 6": "primary"}
    for title, subject, cls, exam, p in APPENDIX_C:
        level = "exam" if exam != "None" else level_of[cls]
        add(title, subject, cls, exam, p, level)

    counts = {"primary": 2, "jss": 2, "sss": 3, "exam": 5}  # from Appendix C rows
    targets = {"primary": 60, "jss": 45, "sss": 55, "exam": 40}
    existing = {r["title"] for r in rows}

    # Primary 4-6
    i = 0
    while counts["primary"] < targets["primary"]:
        series, subject = PRIMARY_SERIES[i % len(PRIMARY_SERIES)]
        grade = 4 + (i // len(PRIMARY_SERIES)) % 3
        title = f"{series} Book {grade}"
        i += 1
        if title in existing:
            continue
        existing.add(title)
        add(title, subject, f"Primary {grade}", "None", price("primary", subject), "primary")
        counts["primary"] += 1

    i = 0
    while counts["jss"] < targets["jss"]:
        series, subject = JSS_SERIES[i % len(JSS_SERIES)]
        grade = 1 + (i // len(JSS_SERIES)) % 3
        title = f"{series} Book {grade}"
        i += 1
        if title in existing:
            continue
        existing.add(title)
        add(title, subject, f"JSS {grade}", "None", price("jss", subject), "jss")
        counts["jss"] += 1

    i = 0
    sss_subjects = list(SSS_SERIES)
    while counts["sss"] < targets["sss"]:
        subject = sss_subjects[i % len(sss_subjects)]
        grade = 1 + (i // len(sss_subjects)) % 3
        base = SSS_SERIES[subject]
        title = f"{base} {grade}" if base.endswith("SSS") else f"{base} - SSS {grade}"
        i += 1
        if title in existing:
            continue
        existing.add(title)
        add(title, subject, f"SSS {grade}", "None", price("sss", subject), "sss")
        counts["sss"] += 1

    i = 0
    while counts["exam"] < targets["exam"]:
        subj_label = EXAM_SUBJECTS[i % len(EXAM_SUBJECTS)]
        kind = ["WAEC", "JAMB", "WAEC"][(i // len(EXAM_SUBJECTS)) % 3]
        variant = (i // (len(EXAM_SUBJECTS) * 3))
        subject = "English Language" if subj_label == "Use of English" else subj_label
        suffix = "" if variant == 0 else f" (Volume {variant + 1})"
        if (i // len(EXAM_SUBJECTS)) % 3 == 2:
            title = f"Exam Focus {subj_label} for WASSCE and UTME{suffix}"
            kind = "WAEC"
        else:
            title = f"{kind} Past Questions and Answers - {subj_label}{suffix}"
        i += 1
        if title in existing:
            continue
        existing.add(title)
        add(title, subject, "SSS 3", kind, price("exam", subject), "exam")
        counts["exam"] += 1

    assert len(rows) == 200, len(rows)
    return rows


COVER_COLOURS = ["#166534", "#1E40AF", "#9A3412", "#6B21A8", "#0F766E", "#854D0E",
                 "#9F1239", "#334155"]


def make_cover(path: Path, title: str, subject: str, cls: str, colour: str) -> None:
    """Placeholder cover: title text on a coloured cover (never a scraped cover)."""
    img = Image.new("RGB", (240, 320), colour)
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 20)
        small = ImageFont.truetype("arial.ttf", 14)
    except OSError:
        font = ImageFont.load_default()
        small = font
    d.rectangle([12, 12, 228, 308], outline="white", width=2)
    words, lines, cur = title.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if d.textlength(test, font=font) > 196:
            lines.append(cur)
            cur = w
        else:
            cur = test
    lines.append(cur)
    y = 40
    for line in lines[:8]:
        d.text((24, y), line, fill="white", font=font)
        y += 26
    d.text((24, 260), subject, fill="white", font=small)
    d.text((24, 280), cls, fill="white", font=small)
    img.save(path, "PNG", optimize=True)


def main() -> None:
    rows = build_rows()
    config.COVERS_DIR.mkdir(parents=True, exist_ok=True)
    for r in rows:
        rel = f"data/covers/book_{r['book_id']:03d}.png"
        r["cover_path"] = rel
        make_cover(config.ROOT / rel, r["title"], r["subject"], r["class_level"],
                   COVER_COLOURS[r["book_id"] % len(COVER_COLOURS)])
    fields = ["book_id", "title", "author", "subject", "class_level", "exam_tag", "publisher",
              "edition_year", "isbn", "new_price_ngn", "est_weight_kg", "price_source",
              "level", "cover_path"]
    with open(config.DATA_DIR / "seed_books.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"seed_books.csv: {len(rows)} rows; covers in data/covers/")


if __name__ == "__main__":
    main()
