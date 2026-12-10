# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Example Co.

"""Invoice helpers for the sample service."""

TAX_RATE = 0.20


def subtotal(items):
    return sum(item["price"] * item["qty"] for item in items)


def tax(amount):
    return amount * TAX_RATE


def total(items):
    base = subtotal(items)
    return base + tax(base)


def format_invoice(customer, items):
    lines = [f"Invoice for {customer}"]
    for item in items:
        lines.append(f"  {item['name']}: {item['price'] * item['qty']:.2f}")
    lines.append(f"Total: {total(items):.2f}")
    return "\n".join(lines)
