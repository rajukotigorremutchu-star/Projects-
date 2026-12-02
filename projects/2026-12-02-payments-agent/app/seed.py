"""Deterministic mock data. The eval set in evals/questions.jsonl depends on these exact records."""

from datetime import datetime, timedelta

from app.db import Base, Customer, LedgerAccount, LogEntry, Refund, SessionLocal, Transaction, get_engine

T0 = datetime(2026, 11, 21, 14, 0, 0)


def _t(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


CUSTOMERS = [
    ("cus_001", "Ava Patel", "ava@example.com", "US", "low"),
    ("cus_002", "Ben Okafor", "ben@example.com", "US", "low"),
    ("cus_003", "Chloe Martin", "chloe@example.com", "FR", "low"),
    ("cus_004", "Dmitri Volkov", "dmitri@example.com", "US", "high"),
    ("cus_005", "Elena Rossi", "elena@example.com", "IT", "low"),
    ("cus_006", "Farid Haddad", "farid@example.com", "US", "low"),
    ("cus_007", "Grace Kim", "grace@example.com", "US", "medium"),
    ("cus_008", "Hiro Tanaka", "hiro@example.com", "JP", "low"),
    ("cus_009", "Isla Brown", "isla@example.com", "GB", "medium"),
    ("cus_010", "Jamal Wright", "jamal@example.com", "US", "low"),
]

ACCOUNTS = [
    # id, owner, kind, currency, balance, available, status
    ("acct_m_acme", "merchant_acme", "merchant", "USD", 48210.55, 45000.00, "active"),
    ("acct_m_globex", "merchant_globex", "merchant", "EUR", 12890.10, 12000.00, "active"),
    ("acct_w_001", "cus_001", "customer_wallet", "USD", 25.00, 25.00, "active"),
    ("acct_w_005", "cus_005", "customer_wallet", "EUR", 310.40, 310.40, "active"),
    ("acct_w_009", "cus_009", "customer_wallet", "USD", 1500.00, 0.00, "frozen"),
]

# id, customer, merchant, source_acct, amount, cur, status, method, last4, failure_code, failure_message, refunded, risk, minute
TRANSACTIONS = [
    ("txn_1001", "cus_001", "acct_m_acme", None, 120.00, "USD", "failed", "card", "4242",
     "insufficient_funds", "The card has insufficient funds to complete the purchase.", 0, 12, 0),
    ("txn_1002", "cus_002", "acct_m_acme", None, 89.99, "USD", "failed", "card", "0002",
     "do_not_honor", "The card was declined by the issuer.", 0, 20, 3),
    ("txn_1003", "cus_003", "acct_m_acme", None, 45.50, "USD", "failed", "card", "0069",
     "expired_card", "The card has expired.", 0, 5, 6),
    ("txn_1004", "cus_004", "acct_m_acme", None, 2500.00, "USD", "failed", "card", "1881",
     "fraud_suspected", "Blocked by risk engine.", 0, 92, 9),
    ("txn_1005", "cus_005", "acct_m_globex", None, 300.00, "EUR", "failed", "card", "3220",
     "authentication_failed", "3D Secure authentication failed.", 0, 18, 12),
    ("txn_1006", "cus_006", "acct_m_acme", None, 75.00, "USD", "failed", "card", "5100",
     "processor_timeout", "The payment processor did not respond in time.", 0, 8, 15),
    ("txn_1007", "cus_007", "acct_m_acme", None, 15.00, "USD", "failed", "card", "0127",
     "incorrect_cvc", "The card's security code is incorrect.", 0, 15, 18),
    ("txn_1008", "cus_008", "acct_m_globex", None, 21000.00, "JPY", "failed", "card", "8431",
     "currency_not_supported", "The merchant does not accept JPY.", 0, 10, 21),
    ("txn_1009", "cus_001", "acct_m_acme", "acct_w_001", 60.00, "USD", "failed", "wallet", None,
     "wallet_insufficient_balance", "Wallet balance too low.", 0, 6, 24),
    ("txn_1010", "cus_009", "acct_m_acme", "acct_w_009", 400.00, "USD", "failed", "wallet", None,
     "account_frozen", "Source account is frozen.", 0, 40, 27),
    ("txn_1011", "cus_002", "acct_m_acme", None, 89.99, "USD", "succeeded", "card", "4444",
     None, None, 0, 14, 30),
    ("txn_1012", "cus_010", "acct_m_acme", None, 999.00, "USD", "succeeded", "card", "7777",
     None, None, 0, 22, 33),
    ("txn_1013", "cus_003", "acct_m_globex", None, 150.00, "EUR", "refunded", "card", "0070",
     None, None, 150.00, 9, 36),
    ("txn_1014", "cus_005", "acct_m_acme", None, 50.00, "USD", "partially_refunded", "card", "3221",
     None, None, 20.00, 11, 39),
    ("txn_1015", "cus_006", "acct_m_acme", None, 75.00, "USD", "pending", "bank_transfer", None,
     None, None, 0, 7, 42),
    ("txn_1016", "cus_007", "acct_m_acme", None, 1200.00, "USD", "failed", "card", "0128",
     "duplicate_transaction", "A transaction with the same idempotency key already exists.", 0, 30, 45),
    ("txn_1017", "cus_007", "acct_m_acme", None, 1200.00, "USD", "succeeded", "card", "0128",
     None, None, 0, 30, 44),
    ("txn_1018", "cus_008", "acct_m_globex", None, 5000.00, "EUR", "failed", "card", "8432",
     "amount_too_large", "The amount exceeds the per-transaction limit.", 0, 25, 48),
    ("txn_1019", "cus_009", "acct_m_globex", None, 45.00, "EUR", "succeeded", "card", "9911",
     None, None, 0, 10, 51),
    ("txn_1020", "cus_010", "acct_m_acme", None, 12.00, "USD", "failed", "card", "7778",
     "network_error", "The card network was unavailable.", 0, 4, 54),
]

# minute offset, level, service, txn, message
LOGS = [
    (0, "INFO", "gateway", "txn_1001", "authorization request sent to issuer for txn_1001 amount=120.00 USD"),
    (0, "WARN", "issuer", "txn_1001", "issuer response code 51 (insufficient funds) for card ending 4242"),
    (3, "WARN", "issuer", "txn_1002", "issuer response code 05 (do not honor) for card ending 0002; no further detail from issuer"),
    (6, "WARN", "gateway", "txn_1003", "card ending 0069 expiry 09/2026 is in the past; declined before issuer call"),
    (9, "INFO", "risk", "txn_1004", "risk score 92 for txn_1004 (threshold 80)"),
    (9, "ERROR", "risk", "txn_1004", "blocked: velocity rule V-3 triggered (6 attempts in 10 minutes) and IP country NG does not match card country US"),
    (12, "INFO", "3ds", "txn_1005", "3DS challenge issued for card ending 3220"),
    (14, "WARN", "3ds", "txn_1005", "3DS challenge failed: cardholder abandoned the challenge after 120s"),
    (14, "WARN", "processor", None, "StripeX processor p99 latency degraded to 28s (region us-east)"),
    (15, "ERROR", "processor", "txn_1006", "upstream processor StripeX timeout after 30000ms for txn_1006; no charge was captured"),
    (16, "INFO", "processor", None, "StripeX latency recovered"),
    (18, "WARN", "issuer", "txn_1007", "issuer response code N7 (CVV2 mismatch) for card ending 0127"),
    (21, "WARN", "gateway", "txn_1008", "merchant acct_m_globex supported currencies are EUR, USD, GBP; received JPY"),
    (24, "WARN", "ledger", "txn_1009", "wallet acct_w_001 available balance 25.00 USD < requested 60.00 USD"),
    (27, "ERROR", "ledger", "txn_1010", "debit rejected: wallet acct_w_009 is frozen (compliance hold, KYC review case KYC-2231)"),
    (30, "INFO", "gateway", "txn_1011", "txn_1011 authorized and captured (customer retried with card ending 4444)"),
    (33, "INFO", "gateway", "txn_1012", "txn_1012 authorized and captured 999.00 USD"),
    (37, "INFO", "refunds", "txn_1013", "full refund 150.00 EUR issued for txn_1013 (reason: item not received)"),
    (40, "INFO", "refunds", "txn_1014", "partial refund 20.00 USD issued for txn_1014 (reason: damaged packaging)"),
    (42, "INFO", "ach", "txn_1015", "ACH transfer for txn_1015 submitted; awaiting settlement, expected by 2026-11-24"),
    (44, "INFO", "gateway", "txn_1017", "txn_1017 authorized and captured 1200.00 USD idempotency_key=ik_77a1"),
    (45, "WARN", "gateway", "txn_1016", "idempotency key ik_77a1 reused; original transaction is txn_1017; request rejected as duplicate"),
    (48, "WARN", "gateway", "txn_1018", "amount 5000.00 EUR exceeds per-transaction card limit 2000.00 EUR for acct_m_globex"),
    (50, "ERROR", "network", None, "INC-778: Visa network outage detected, card authorizations failing"),
    (54, "ERROR", "network", "txn_1020", "card network unavailable (Visa) for txn_1020, incident INC-778"),
    (62, "INFO", "network", None, "INC-778 resolved: Visa network authorizations recovered"),
]


def seed(drop: bool = True) -> None:
    engine = get_engine()
    if drop:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        if s.get(Customer, "cus_001"):
            return
        for cid, name, email, country, risk in CUSTOMERS:
            s.add(Customer(id=cid, name=name, email=email, country=country, risk_level=risk))
        for aid, owner, kind, cur, bal, avail, status in ACCOUNTS:
            s.add(LedgerAccount(id=aid, owner_id=owner, kind=kind, currency=cur, balance=bal,
                                available=avail, status=status))
        for (tid, cus, merch, src, amt, cur, status, method, last4, code, msg,
             refunded, risk, minute) in TRANSACTIONS:
            s.add(Transaction(id=tid, customer_id=cus, merchant_account_id=merch, source_account_id=src,
                              amount=amt, currency=cur, status=status, method=method, card_last4=last4,
                              failure_code=code, failure_message=msg, refunded_amount=refunded,
                              risk_score=risk, created_at=_t(minute), metadata_={}))
        s.flush()
        for minute, level, service, txn, message in LOGS:
            s.add(LogEntry(ts=_t(minute), level=level, service=service, transaction_id=txn, message=message))
        s.add(Refund(id="re_0001", transaction_id="txn_1013", amount=150.00, reason="item not received",
                     approved_by="ops@seed", created_at=_t(37)))
        s.add(Refund(id="re_0002", transaction_id="txn_1014", amount=20.00, reason="damaged packaging",
                     approved_by="ops@seed", created_at=_t(40)))
        s.commit()


if __name__ == "__main__":
    seed()
    print("seeded")
