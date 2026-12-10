"""Invoice helpers for the sample service."""

from decimal import ROUND_HALF_UP, Decimal

TAX_RATE = Decimal("0.20")
CENT = Decimal("0.01")


def subtotal(items):
    return sum(Decimal(str(item["price"])) * item["qty"] for item in items)


def tax(amount):
    return (amount * TAX_RATE).quantize(CENT, rounding=ROUND_HALF_UP)


def total(items):
    base = subtotal(items)
    return base + tax(base)


def format_invoice(customer, items):
    lines = [f"Invoice for {customer}"]
    for item in items:
        lines.append(f"  {item['name']}: {item['price'] * item['qty']:.2f}")
    lines.append(f"Tax: {tax(subtotal(items)):.2f}")
    lines.append(f"Total: {total(items):.2f}")
    return "\n".join(lines)
