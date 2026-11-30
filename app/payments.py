"""Payments - SIMULATED for the prototype (SRS 3.12, v2.1).

No external provider, no keys, no card data, no webhook (FR-49 to FR-55, NFR-32).
Phase 2 (FR-56) replaces the implementation of initialize_payment / confirm_payment /
refund_payment / pay_seller behind these same names, without touching orders, pickup,
points, location or access code.
"""
from __future__ import annotations

import csv
import io
import secrets
import string

from app import config, db, rules
from app.db import now, now_iso

PROVIDER = "simulated"
FAIL_COPY = ("Your simulated payment did not go through, so no money was taken for this "
             "order. Your book is held for {time_left}.")
ERROR_COPY = ("We could not start the simulated checkout. Your book is still held. "
              "Please try again.")


def _ref(order_id: int | str, prefix: str = "BL-SIM") -> str:
    rand = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
    return f"{prefix}-{now():%Y%m%d}-{order_id}-{rand}"


def _services():
    from app import services
    return services


def time_left_text(order: dict) -> str:
    until = db.parse(order.get("reserved_until"))
    if not until:
        return "a short while"
    mins = max(0, int((until - now()).total_seconds() // 60))
    return f"{mins} more minutes" if mins != 1 else "1 more minute"


def order_total_kobo(order: dict) -> int:
    """Amounts are always recomputed inside BookLoop, never trusted from the browser."""
    return int(order["buyer_pays_ngn"]) * 100


# ---- FR-49/50: start the simulated checkout ---------------------------------------

def simulate_checkout(order_id: int, buyer: dict) -> dict:
    svc = _services()
    order = svc.get_order(order_id)
    if not order or order["buyer_id"] != buyer["user_id"]:
        raise svc.ServiceError(config.ACCESS_DENIED)
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT * FROM Payments WHERE order_id=? AND status IN ('simulated_pending',"
            "'simulated_success') ORDER BY payment_id DESC LIMIT 1", (order_id,)).fetchone()
    if existing:
        if existing["status"] == "simulated_success":
            raise svc.ServiceError("This order is already paid (simulated). Check My Books.")
        return _screen(order, dict(existing))
    if order["status"] != "reserved_unpaid":
        raise svc.ServiceError(f"This order is '{svc.STATUS_TEXT.get(order['status'])}'.")
    if db.parse(order["reserved_until"]) < now():
        raise svc.ServiceError("The 30-minute hold on this book has ended. Choose the book again "
                               "if it is still available.")
    ref = _ref(order_id)
    try:
        with db.connect() as conn:
            conn.execute(
                """INSERT INTO Payments (order_id, reference, provider, mode, amount_kobo, currency,
                   status, payer_kind, channel, raw_status, created_at, updated_at)
                   VALUES (?,?,?,?,?,'NGN','simulated_pending','buyer','simulated','created',?,?)""",
                (order_id, ref, PROVIDER, "simulated", order_total_kobo(order), now_iso(),
                 now_iso()))
            svc.transition(conn, order_id, "start_payment", buyer["user_id"],
                           f"Simulated checkout started, ref {ref}", notify_parties=False)
            conn.execute("UPDATE Orders SET payment_reference=? WHERE order_id=?", (ref, order_id))
    except db.sqlite3.Error as exc:
        raise svc.ServiceError(ERROR_COPY) from exc
    with db.connect() as conn:
        pay = dict(conn.execute("SELECT * FROM Payments WHERE reference=?", (ref,)).fetchone())
    return _screen(svc.get_order(order_id), pay)


def _screen(order: dict, pay: dict) -> dict:
    return {"reference": pay["reference"],
            "checkout_screen": {"label": config.SIM_LABEL, "order_id": order["order_id"],
                                "title": order["title"], "amount_ngn": pay["amount_kobo"] // 100,
                                "pickup_school": order["pickup_school"],
                                "distance_text": order["distance_text"],
                                "actions": ["Pay (simulated)", "Simulate a failed payment",
                                            "Cancel"]}}


# ---- FR-51: the ONLY path to paid_simulated -----------------------------------------

def confirm_simulated(reference: str, amount_kobo: int | None = None,
                      currency: str = "NGN", actor_id: int | None = None) -> dict:
    svc = _services()
    with db.connect() as conn:
        pay = conn.execute("SELECT * FROM Payments WHERE reference=?", (reference,)).fetchone()
    if not pay:
        svc.queue_admin("payment_mismatch", "payment", None,
                        f"Unknown simulated reference {reference!r}")
        raise svc.ServiceError("We could not find that simulated payment.")
    pay = dict(pay)
    if pay["status"] == "simulated_success":
        return pay  # idempotent: a second confirmation changes nothing (NFR-33)
    if pay["status"] != "simulated_pending":
        raise svc.ServiceError("This simulated payment is no longer open. Start the simulated "
                               "checkout again.")
    order = svc.get_order(pay["order_id"])
    expected = order_total_kobo(order)
    sent = expected if amount_kobo is None else int(amount_kobo)
    if sent != expected or pay["amount_kobo"] != expected or currency != "NGN":
        _fail(pay, order, "amount_or_currency_mismatch", actor_id)
        svc.queue_admin("payment_mismatch", "order", order["order_id"],
                        f"Ref {reference}: expected {expected} kobo NGN, got {sent} {currency}.")
        raise svc.ServiceError(FAIL_COPY.format(time_left=time_left_text(order)))
    if db.parse(order["reserved_until"]) < now():
        _fail(pay, order, "window_expired", actor_id)
        raise svc.ServiceError("The 30-minute hold on this book ended before payment.")
    ts = now_iso()
    with db.connect() as conn:
        cur = conn.execute("UPDATE Payments SET status='simulated_success', paid_at=?, "
                           "verified_at=?, raw_status='success', updated_at=? WHERE reference=? "
                           "AND status='simulated_pending'", (ts, ts, ts, reference))
        if cur.rowcount == 1:
            svc.transition(conn, order["order_id"], "confirm_paid", actor_id,
                           f"Simulated payment confirmed, ref {reference}")
    if order["voucher_ngn"]:
        svc.award_points(order["buyer_id"],
                         -(order["voucher_ngn"] // config.VOUCHER_VALUE_NGN)
                         * config.POINTS_VOUCHER_COST, "voucher_spend", "order", order["order_id"])
    with db.connect() as conn:
        return dict(conn.execute("SELECT * FROM Payments WHERE reference=?",
                                 (reference,)).fetchone())


def _fail(pay: dict, order: dict, why: str, actor_id: int | None) -> None:
    svc = _services()
    with db.connect() as conn:
        conn.execute("UPDATE Payments SET status='simulated_failed', raw_status=?, updated_at=? "
                     "WHERE reference=? AND status='simulated_pending'",
                     (why, now_iso(), pay["reference"]))
        if order["status"] == "payment_pending":
            svc.transition(conn, order["order_id"], "payment_failed", actor_id,
                           f"Simulated payment failed ({why})", notify_parties=False)


def fail_simulated(reference: str, actor_id: int | None = None,
                   why: str = "simulated_failure") -> str:
    """FR-53: Simulate a failed payment / Cancel. Never credits, never awards."""
    svc = _services()
    with db.connect() as conn:
        pay = conn.execute("SELECT * FROM Payments WHERE reference=?", (reference,)).fetchone()
    if not pay or pay["status"] != "simulated_pending":
        raise svc.ServiceError("This simulated payment is no longer open.")
    order = svc.get_order(pay["order_id"])
    _fail(dict(pay), order, why, actor_id)
    return FAIL_COPY.format(time_left=time_left_text(order))


# Interface names kept for Phase 2 (FR-52) ------------------------------------------

def initialize_payment(order_id: int, buyer: dict) -> dict:
    return simulate_checkout(order_id, buyer)


def confirm_payment(reference: str, amount_kobo: int | None = None, currency: str = "NGN",
                    actor_id: int | None = None) -> dict:
    return confirm_simulated(reference, amount_kobo, currency, actor_id)


# ---- FR-39: sponsor-funded Girls First copy --------------------------------------

def sponsor_fund_order(order_id: int, actor: dict) -> dict:
    """The buyer applies the sponsor fund at checkout, or a sponsor funds the copy from
    the sponsor dashboard (fund-a-copy). Either way the buyer pays N0."""
    svc = _services()
    order = svc.get_order(order_id)
    if actor.get("role") == "sponsor":
        buyer = svc.get_user(order["buyer_id"])
        sponsor_id = actor["user_id"]
        if svc.sponsor_balance(sponsor_id) < order["price_ngn"]:
            raise svc.ServiceError("The sponsor fund balance is too low for this copy.")
    else:
        buyer = actor
        sponsor_id = svc.default_sponsor_id()
        if order["buyer_id"] != buyer["user_id"]:
            raise svc.ServiceError(config.ACCESS_DENIED)
    if not svc.sponsor_eligible(order, buyer):
        raise svc.ServiceError("Sponsor funding is not available for this order.")
    ref = _ref(order_id, "BL-SIM-SPN")
    ts = now_iso()
    with db.connect() as conn:
        conn.execute("UPDATE Payments SET status='simulated_failed', raw_status='replaced_by_"
                     "sponsor', updated_at=? WHERE order_id=? AND status='simulated_pending'",
                     (ts, order_id))
        conn.execute("UPDATE Orders SET sponsor_funded=1, sponsor_id=?, buyer_pays_ngn=0, "
                     "commission_ngn=0, school_fee_ngn=0, seller_credit_ngn=price_ngn, "
                     "voucher_ngn=0, payment_reference=? WHERE order_id=?",
                     (sponsor_id, ref, order_id))
        conn.execute(
            """INSERT INTO Payments (order_id, reference, provider, mode, amount_kobo, status,
               payer_kind, paid_at, verified_at, raw_status, created_at, updated_at)
               VALUES (?,?,?,?,?,'simulated_success','sponsor',?,?,'sponsor_balance',?,?)""",
            (order_id, ref, PROVIDER, "simulated", order["price_ngn"] * 100, ts, ts, ts, ts))
        conn.execute("INSERT INTO SponsorLedger (sponsor_id, delta_ngn, reason, order_id, "
                     "payment_reference, created_at) VALUES (?,?,?,?,?,?)",
                     (sponsor_id, -order["price_ngn"], "Girls First copy funded", order_id, ref,
                      ts))
        if order["status"] == "reserved_unpaid":
            svc.transition(conn, order_id, "start_payment", actor["user_id"],
                           "Sponsor funding", notify_parties=False)
        svc.transition(conn, order_id, "confirm_paid", actor["user_id"],
                       f"Paid for by a BookLoop sponsor (simulated), ref {ref}")
    svc.log_audit(actor["user_id"], "sponsor_fund_spend", "order", order_id,
                  f"{rules.naira(order['price_ngn'])} from sponsor fund, ref {ref}")
    return svc.get_order(order_id)


def sponsor_topup(sponsor: dict, amount_ngn: int) -> str:
    """Sponsor adds to the fund through a simulated checkout (no card data)."""
    svc = _services()
    if sponsor.get("role") != "sponsor" or amount_ngn <= 0:
        raise svc.ServiceError(config.ACCESS_DENIED)
    ref = _ref("FUND", "BL-SIM")
    ts = now_iso()
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO Payments (order_id, reference, provider, mode, amount_kobo, status,
               payer_kind, paid_at, verified_at, raw_status, created_at, updated_at)
               VALUES (NULL,?,?,?,?,'simulated_success','sponsor',?,?,'topup',?,?)""",
            (ref, PROVIDER, "simulated", int(amount_ngn) * 100, ts, ts, ts, ts))
        conn.execute("INSERT INTO SponsorLedger (sponsor_id, delta_ngn, reason, payment_reference,"
                     " created_at) VALUES (?,?,?,?,?)",
                     (sponsor["user_id"], int(amount_ngn), "fund top-up (simulated)", ref, ts))
    svc.log_audit(sponsor["user_id"], "sponsor_topup", "sponsor", sponsor["user_id"],
                  f"{rules.naira(amount_ngn)} simulated, ref {ref}")
    return ref


# ---- FR-54: simulated seller payout ledger ---------------------------------------

def pay_seller(order_id: int) -> dict:
    svc = _services()
    order = svc.get_order(order_id)
    if order["status"] != "completed":
        if order["payout"]:
            return order["payout"]
        raise svc.ServiceError("A simulated payout is recorded only for completed orders.")
    ts = now_iso()
    with db.connect() as conn:
        try:
            conn.execute("INSERT INTO Payouts (order_id, seller_id, amount_ngn, mode, status, "
                         "created_at, sent_at) VALUES (?,?,?,'simulated',"
                         "'payout_simulated_recorded',?,?)",
                         (order_id, order["seller_id"], order["seller_credit_ngn"], ts, ts))
        except db.sqlite3.IntegrityError:
            pass  # already recorded - idempotent
        svc.transition(conn, order_id, "payout_recorded", None,
                       f"Simulated payout of {rules.naira(order['seller_credit_ngn'])} recorded")
        return dict(conn.execute("SELECT * FROM Payouts WHERE order_id=?",
                                 (order_id,)).fetchone())


# ---- FR-55: simulated refunds -------------------------------------------------------

def refund_payment(order_id: int, amount_ngn: int | None, reason: str, actor: dict | None,
                   final_status: str = "refunded") -> dict:
    """Full refund when amount is None; partial refunds only by Admin with a reason."""
    svc = _services()
    order = svc.get_order(order_id)
    actor_id = actor["user_id"] if actor else None
    with db.connect() as conn:
        pay = conn.execute("SELECT * FROM Payments WHERE order_id=? AND status IN "
                           "('simulated_success','partially_refunded_simulated') ORDER BY "
                           "payment_id DESC LIMIT 1", (order_id,)).fetchone()
    if not pay:
        raise svc.ServiceError("There is no simulated payment to refund on this order.")
    pay = dict(pay)
    remaining = pay["amount_kobo"] - pay["refunded_kobo"]
    ts = now_iso()
    if amount_ngn is not None and amount_ngn * 100 < remaining:
        if not actor or actor.get("role") != "platform_admin" or not reason.strip():
            raise svc.ServiceError("Only an admin can make a partial refund, with a reason.")
        with db.connect() as conn:
            conn.execute("UPDATE Payments SET status='partially_refunded_simulated', "
                         "refunded_kobo=refunded_kobo+?, refund_reason=?, updated_at=? WHERE "
                         "payment_id=?", (amount_ngn * 100, reason, ts, pay["payment_id"]))
        svc.log_audit(actor_id, "partial_refund_simulated", "order", order_id,
                      f"{rules.naira(amount_ngn)}: {reason}")
        return svc.get_order(order_id)
    with db.connect() as conn:
        conn.execute("UPDATE Payments SET status='refund_simulated_pending', updated_at=? WHERE "
                     "payment_id=?", (ts, pay["payment_id"]))
        if order["status"] in ("completed", "payout_simulated_recorded"):
            conn.execute("UPDATE Orders SET status='disputed' WHERE order_id=?", (order_id,))
        svc.transition(conn, order_id, "refund_start", actor_id, f"Simulated refund: {reason}")
        conn.execute("UPDATE Payments SET status='refunded_simulated', refunded_kobo=amount_kobo,"
                     " refund_reason=?, updated_at=? WHERE payment_id=?",
                     (reason, now_iso(), pay["payment_id"]))
        conn.execute("UPDATE Payouts SET status='payout_simulated_reversed', failure_reason=? "
                     "WHERE order_id=?", (f"Reversed by simulated refund: {reason}", order_id))
        if pay["payer_kind"] == "sponsor" and order["sponsor_id"]:
            conn.execute("INSERT INTO SponsorLedger (sponsor_id, delta_ngn, reason, order_id, "
                         "payment_reference, created_at) VALUES (?,?,?,?,?,?)",
                         (order["sponsor_id"], order["price_ngn"], "refund to sponsor fund",
                          order_id, pay["reference"], now_iso()))
        action = "expire_after_refund" if final_status == "expired" else "refunded"
        svc.transition(conn, order_id, action, actor_id, "Simulated refund recorded")
        # The listing returns to live only after the simulated refund is recorded.
        # ...unless the buyer already collected it: that copy is no longer on the shelf.
        conn.execute("UPDATE Listings SET status=? WHERE listing_id=? AND status IN "
                     "('reserved','sold')",
                     ("withdrawn" if order["collected_at"] else "live", order["listing_id"]))
    svc.reverse_points_for("order", order_id)
    svc.log_audit(actor_id, "refund_simulated", "order", order_id, reason)
    return svc.get_order(order_id)


# ---- FR-31: recycler payment to the school cluster -----------------------------------

def record_recycler_payment(pickup_id: int, amount_ngn: int) -> str:
    ref = _ref(f"RCY{pickup_id}", "BL-SIM")
    ts = now_iso()
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO Payments (order_id, reference, provider, mode, amount_kobo, status,
               payer_kind, paid_at, verified_at, raw_status, created_at, updated_at)
               VALUES (NULL,?,?,?,?,'simulated_success','recycler',?,?,'recycle_payment',?,?)""",
            (ref, PROVIDER, "simulated", int(amount_ngn) * 100, ts, ts, ts, ts))
    return ref


# ---- NFR-38: reconciliation export ---------------------------------------------

def reconciliation(order_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = [{"type": "payment", **dict(r)} for r in conn.execute(
            "SELECT reference, mode, amount_kobo, currency, status, refunded_kobo, payer_kind, "
            "created_at, paid_at, updated_at FROM Payments WHERE order_id=? ORDER BY payment_id",
            (order_id,))]
        rows += [{"type": "payout", "reference": f"PAYOUT-{r['order_id']}", "mode": r["mode"],
                  "amount_kobo": r["amount_ngn"] * 100, "currency": "NGN", "status": r["status"],
                  "refunded_kobo": 0, "payer_kind": "bookloop", "created_at": r["created_at"],
                  "paid_at": r["sent_at"], "updated_at": r["sent_at"]}
                 for r in conn.execute("SELECT * FROM Payouts WHERE order_id=?", (order_id,))]
    return rows


def reconciliation_csv(order_id: int) -> str:
    rows = reconciliation(order_id)
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return buf.getvalue()
