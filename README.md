# BookLoop

**Turn dead textbooks into cheap learning and clean recycling.**
10Alytics Global Hackathon 2026 - Education Track - SDG 12 (Responsible Consumption and Production).

One platform, three flows:

1. **Sell** a book you no longer use. BookLoop scores its condition (Health Score 0-100), triages it
   (Resell / Repair-Donate / Recycle) and predicts a fair price, with three reasons.
2. **Buy cheap** - find the book for your class at 50-70% off a new copy. Handover happens only at a
   verified school pickup point, with a 4-digit pickup code. No home addresses, ever.
3. **Recycle** a book too damaged to resell. It waits in the school cluster pool and goes to the
   nearest verified recycler, who weighs it and pays by weight. Never burnt or dumped.

Hosted demo: _add the Streamlit Community Cloud link here after deploying_.

## Run it locally (3 commands)

```bash
pip install -r requirements.txt
python scripts/verify_seed.py      # optional: builds the demo DB and checks the Appendix E baseline
streamlit run app.py               # http://localhost:8501
```

The first run builds `data/bookloop.db` from the seed CSVs automatically. Deleting the DB file and
restarting restores the full demo. Admins can also use **Admin > Reset demo** (type `RESET`), or
run `python scripts/reset_demo.py`.

No sign-in is needed to browse. The app opens on Home with real listings for everyone.

## Two data modes: sample demo (default, for judges) and live pilot

Each mode has its own database file (`bookloop-demo.db`, `bookloop.db`); set `BOOKLOOP_MODE=pilot` to
open the pilot. Switching never touches the other file. The shared demo admin cannot sign in to a
pilot, download backups, or see real emails. Pickup codes lock after five tries.

**Pilot mode** is for real testing with real people and real books:

* The site starts with the 200-title catalogue and the six one-tap demo login accounts - and
  **nothing fake**: no schools, listings, people, orders or history.
* Testers sign up (instant) and, if their school is not listed, **add it** at sign-up, in
  Profile or on the Sell page (name, state, LGA, handover spot). It works at once, shows
  "not yet verified", and lands in the Admin queue. A Platform Admin verifies it and sets the
  exact location (until then distance uses the LGA centre).
* A teacher who signs up as **School Admin** for a school runs its handovers (drop-off and
  pickup code). An admin can also link any user to a school in Admin > Users.
* Sellers list **their own books with their own photos**. The Impact Dashboard and leaderboards
  count **only pilot activity**, from the pilot start date.
* There are no recyclers in a fresh pilot: recycled books wait in their school pool until an
  admin adds a real, verified recycler (Admin > Recyclers).

**Sample demo mode** loads the full seed dataset (Appendix E baseline, labelled "Sample data" in
the header) - a backup for judging if the pilot is thin. Switch either way in **Admin > Reset
demo** (type `RESET`). Both wipe all data. 

**Testing with minors:** get school or parental consent before students under 18 join; ask
testers to use a first name only if they prefer (leaderboards already show first name + initial),
and never to photograph anything but the book. Payments stay simulated in both modes.

## Built to scale: pickup points, not one teacher per school

Handover safety comes from public, staffed places, but no single person can block a handover:

* **Self-service handover (default).** Buyer and seller meet at the pickup point; the buyer
  shows their 4-digit code and the seller types it into My books. That completes the sale,
  records the payout and awards points. No staff time needed. The buyer can still report a
  problem within 7 days, which goes to the pickup point's desk.
* **Pickup point desk.** For books left at a counter, and for disputes. Run by the point's
  host (its School Admin) **and any number of helpers** - a librarian, prefects, volunteers -
  added by email on the desk's Helpers tab. Helpers handle drop-offs, codes and disputes; only
  the host approves student badges and manages helpers.
* **Community hubs.** A pickup point can be a school, library, NGO centre, place of worship,
  bookshop or community centre - so BookLoop keeps working in school holidays and for students
  whose school hasn't joined.
* **Bulk onboarding.** Admin > Schools > Import many pickup points (CSV: name, state, lga,
  kind, handover_spot, hours, lat, lon) onboards an NGO network or an education board's school
  list in one step.
* **Sustainability.** Admin > Settings > pickup point fee (0-4%) pays the school or hub that
  hosts each handover, so hosting is worth their time (production plan: 8% commission + 4% fee,
  seller keeps 88%). Recycling payouts go to the school cluster.
* **Bottleneck watch.** Admin > Overview lists pickup points with paid books not handed over
  after 3 days; sellers get an automatic reminder after 2 days and unhanded books are refunded
  after 7.
* **Safe upgrades.** Database changes are additive migrations that run on boot
  (`db.migrate`), so new versions deploy onto the live volume without losing data.

## Demo accounts (one-tap logins in both modes)

| Login | Password | Role / lands on |
|---|---|---|
| adaeze@demo.bookloop | demo1234 | Student buyer, Girls First eligible |
| tunde@demo.bookloop | demo1234 | Student seller |
| okafor@demo.bookloop | demo1234 | School Admin, Lagos (Demo Secondary School, Ikeja) |
| greenpaper@demo.bookloop | demo1234 | Recycler - Pickups page |
| admin@demo.bookloop | demo1234 | Platform Admin - Admin page (Reset demo lives here) |
| sponsor@demo.bookloop | demo1234 | Sponsor - Sponsor dashboard, seed fund N50,000 |

All six are one-tap buttons on every sign-in prompt.
**Demo accounts use a shared demo password on seed data only. Never reuse this pattern in production.**

## A 3-minute walkthrough

1. **Signed out:** Home -> open *New General Mathematics for SSS 1* (Tunde's copy, score 95, N3,400,
   save 55%) -> tap **Buy this book** -> the sign-in prompt appears here and only here -> tap
   **Adaeze - Buyer** -> you are back on the same book -> confirm the breakdown and pickup point ->
   **Simulated checkout** -> **Pay (simulated)** -> pickup code.
2. **Okafor (School Admin):** Today's pickups -> confirm drop-off (condition Match) -> enter
   Adaeze's code -> completed. Tunde gets a simulated payout and +50 points, Adaeze +20, the Impact
   Dashboard moves.
3. **Tunde:** Sell a book -> answer the six questions with damaged answers -> score below 40 ->
   **Send to recycling**. The Lagos-Mainland pool starts at 19.8 kg, so one more book crosses
   20 kg and proposes a pickup for next Friday, 2-4 pm.
4. **GreenPaper (Recycler):** Pickups -> confirm collection -> enter weighed kg -> record the
   simulated payment. Contributors get +20 points per book; weighed kg replaces the estimate.
5. **Impact and forecast:** live totals, the CO2 method, and the demand forecast with a **Why?** for
   every cell.

## Honesty notes (SRS 5.1, 10.3)

* **Data.** The four supplied CSVs are global education datasets. They contain **no Nigerian
  textbook prices, no listings and no recycler data**. They are used only for problem sizing, demand
  targeting, launch prioritisation, Girls First rationale and impact context. **Every price, book,
  user, school, recycler and history row in BookLoop is seed data**, generated by
  `scripts/make_seed_books.py` and `scripts/make_seed_activity.py` (random seed 42).
  Book titles are real Nigerian curriculum series; ISBNs are `SEED-xxx`, never invented.
* **Payments are simulated in this prototype - no real money moves.** There is no payment provider,
  no keys, no card form and no webhook. Every checkout, payment, payout and refund screen says:
  *"Simulated checkout - prototype only. No real money moves and no card details are collected."*
  Real Paystack is Phase 2 (FR-56): it replaces the inside of `app/payments.py` behind the same
  function names (`initialize_payment`, `confirm_payment`, `refund_payment`, `pay_seller`) without
  touching orders, pickup, points, location or access code.
* **Location.** Distances are straight-line Haversine figures from the buyer's school (or their
  chosen area, or a rounded browser location) to the **school pickup point**, never a home. They
  are labelled *Pickup distance* and are never described as road distance or travel time. School,
  recycler and LGA coordinates are approximate locality coordinates - **seed location data**.
  There is one distance function: `location.distance_km`.
* **CO2 is a modelled estimate** using 1.8 kg CO2e per kg of paper (a demo assumption in
  `app/config.py`, to be replaced by a sourced lifecycle factor). Weighed kg is measured in the
  product; in the demo, history kg is seed data.
* **Access.** Guests browse everything public. Sign-up is instant with any email and a password -
  no confirmation email, code or Google sign-in. School verification is a badge, never a gate.

## Architecture

```
Browser -> Streamlit (app.py + app/views/*) -> service layer (app/services.py)
        -> payments (app/payments.py, simulated) -> location (app/location.py, Haversine)
        -> ML inference (app/ml.py + app/rules.py fallbacks + app/ml_explain.py reasons)
        -> SQLite (data/bookloop.db) + CSV (data/source, data/clean, data/seed_*)
Notebook (notebooks/bookloop_analysis_and_models.ipynb) trains and exports data/model_*.pkl
```

There is no separate REST API, storefront or webhook receiver. The service-layer functions are the
internal API contract (SRS 8.5). All thresholds live in `app/config.py`. All durable state lives in
SQLite; session state holds only the user id, filters, drafts and intents.

**Scaling path (NFR-22, design only - no load test was run):** catalogue (Books) is separate from
copies (Listings), search is paginated (20 per page), and growth is cluster by cluster: each new
school adds sellers, buyers and a recycle pool; the cluster threshold and the priority index work
unchanged for the next state or country - only seed/reference data changes.

## Models (from the notebook, test sets, random seed 42)

| Model | Algorithm | Training rows | Test result | Floor |
|---|---|---|---|---|
| ML-01 Demand Forecast | RandomForestClassifier (200 trees, depth 8) | 432 synthetic cell-terms | accuracy 0.540, macro F1 0.536; most-frequent dummy 0.345 | above dummy - pass; >= 0.65 - **missed** |
| ML-02 Fair Price Predictor | RandomForestRegressor (300 trees, depth 10) on price / new price | 1,200 synthetic copies | MAE N35.9, RMSE N51.4, R2 0.994; Ridge baseline MAE N236.7 | MAE <= 15% of mean new price (N813) - pass |
| ML-03 Triage Classifier | RandomForestClassifier (200 trees) | 1,000 synthetic copies | accuracy 1.000 | >= 0.90 - pass |

Read these honestly: all three are trained on synthetic data generated from BookLoop's own rules
and seed catalogue. They prove the pipeline works end to end; they are not evidence of real-world
accuracy. ML-03 labels are rule-derived, so 1.000 is expected - its value is flagging borderline
copies for photo review. ML-01 beats the baseline but misses the 0.65 floor on a deliberately noisy synthetic outcome. A variant with noise-free labels scored 0.954; we do not claim it, because it mostly re-learns the formula that made the labels. Every model has a rule fallback with the same
inputs and outputs - delete the `.pkl` files and every flow still works (Admin shows a banner).

To retrain: `python scripts/build_notebook.py && python scripts/run_notebook.py`.
The model files need scikit-learn 1.9.1 (pinned); with another version the app falls back to rules.

## Tests and the Hour 10 test log

```bash
python -m pytest -q        # 93 passed
```

| Area | Covered by |
|---|---|
| TC-01 to TC-04, TC-15, TC-33 | `tests/test_rules.py` |
| TC-05 to TC-14, TC-16, TC-17, TC-19 to TC-21, TC-24, TC-26 to TC-32, TC-34, TC-35, TC-39, TC-40, edge cases | `tests/test_services.py` |
| TC-20, TC-36, TC-37, TC-38, Flow B click-through | `tests/test_app_flows.py` (Streamlit AppTest) |
| AC-10 / Appendix E baseline | `scripts/verify_seed.py` (GATE PASS) |

Measured locally (Windows laptop, seed data): filtered search 0.09 s (NFR-02 target < 1 s);
distance for 20 cards < 1 ms (NFR-35 < 200 ms); Reset Demo 1.0 s (NFR-23 < 30 s). The app was
also loaded in Edge at phone width (420 px).

**Not yet verified (manual checks still to do before submission):** NFR-01 page load on throttled
3G, NFR-19 first-load size (the Streamlit framework bundle itself is outside our control),
TC-22 keyboard-only flow and greyscale check, TC-23 offline run, and the deployed-site walkthrough
(TC-36 on the hosted link). Known gaps:

* **The four supplied CSVs are not in this repository yet.** Put them in `data/source/` with their
  original names and re-run the notebook. Part 1 then reproduces every SRS 5.2 figure (or flags a
  mismatch), draws the six charts and writes `data/clean/priority_index.csv`. Until then the app uses
  documented fallback context (priority 0.5 and the SRS 5.2 figures) and the forecast footer says so.
* `st.image` cannot set alt text, so every photo is shown next to its title text instead (NFR-08).
* A browser refresh signs the user out (Streamlit session). No data is lost - orders, payments
  and drafts already saved are in SQLite (NFR-10).
* TC-02 in the SRS expects a destroyed book to score 0, but FR-11's own table gives "Heavy pen" 4
  points, so the minimum possible score is 4. The tests follow FR-11.

## Repository layout

```
app.py                       entry point, navigation, header
app/  config.py db.py rules.py ml.py ml_explain.py services.py components.py payments.py location.py
app/views/                   home search book_detail checkout sell my_books recycle impact
                             leaderboard school_admin admin profile signin
notebooks/                   bookloop_analysis_and_models.ipynb
data/source/                 the 4 supplied CSVs (add them - original names)
data/clean/                  cleaned copies + priority_index.csv (written by the notebook)
data/seed_*.csv              seed catalogue, users, schools, recyclers, listings, history
data/covers/                 generated placeholder covers (title text on a coloured cover)
data/model_*.pkl             trained models (committed so cloud inference works)
scripts/                     make_seed_books, make_seed_activity, reset_demo, verify_seed,
                             build_notebook, run_notebook
tests/                       pytest suite
docs/                        SRS and pitch deck (add docs/SRS-BookLoop-v2.1.pdf, docs/pitch-deck.pdf)
```

## Deploying (Railway, with persistent storage)

BookLoop runs from the `Dockerfile` on [Railway](https://railway.com). Live data - the SQLite
database and every tester's photo - lives in `BOOKLOOP_DATA_DIR`, which points at a Railway
**volume**, so nothing resets on restart or redeploy.

1. Railway: **New Project > Deploy from GitHub repo** > choose this repo. It builds the Dockerfile
   (`railway.json` sets the health check `/_stcore/health`).
2. On the service: **Settings > Volumes > Add volume**, mount path **`/data`**.
3. **Variables:** `BOOKLOOP_DATA_DIR=/data` (already the Dockerfile default) and
   `BOOKLOOP_MODE=demo` for judges (default) or `pilot` for real testing.
4. **Settings > Networking > Generate domain** - that URL is the judges' and testers' link.

The first start creates the database on the volume. Pushing to `main` redeploys; the volume keeps
the data. **Backups:** Admin > Backup and reset > Prepare backup downloads the database and all
photos as one zip - do this before any reset and regularly during the pilot.

No secrets are needed: the prototype has no payment keys. Streamlit Community Cloud also runs the
code, but its storage resets on every restart, so use it only for a throwaway demo. If hosting
fails on the day, run locally and screen-share; the demo video is the second backup.

Local run with notebook tools: `pip install -r requirements-dev.txt`.
