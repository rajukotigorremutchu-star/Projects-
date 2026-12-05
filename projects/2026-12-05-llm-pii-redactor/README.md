# redactkit — reversible PII redaction for LLM prompts

## Problem

Support tickets, chat logs and emails often contain personal data: email addresses,
phone numbers, card numbers, bank accounts. When that text is sent to a hosted LLM
for summarising or drafting a reply, the personal values usually are not needed for
the task, but the model still needs to know that "the email in message 1" and "the
email in message 3" are the same address, and the final reply sent back to the
customer needs the real values. `redactkit` replaces personal values with stable
placeholders such as `[EMAIL_1]` before the call, keeps the mapping locally, and puts
the real values back into the model's reply afterwards. It uses only the Python
standard library.

## Architecture

```
redactkit/
  detectors.py  regex detectors + validators, overlap resolution -> list[Span]
  redactor.py   Vault (placeholder <-> value map, JSON persistence), Redactor.redact / restore
  cli.py        scan, redact and restore commands over JSONL files
data/
  messages.jsonl  7 synthetic customer messages (input to redact)
  replies.jsonl   4 synthetic model replies with placeholders (input to restore)
```

Flow: `text -> detect() -> spans -> Vault.token_for() -> redacted text -> LLM -> reply -> restore() -> final text`

- **Detectors.** Each kind is a regular expression plus a validator that rejects
  values with the right shape but an impossible content:
  - `EMAIL`: shape only.
  - `CREDIT_CARD`: 13 to 19 digits with optional spaces or dashes, Luhn checksum.
  - `IBAN`: country code, check digits, groups; ISO 13616 mod-97 checksum.
  - `SSN`: US `ddd-dd-dddd`, rejecting areas 000, 666 and 9xx and all-zero groups.
  - `IPV4`: four octets, each 0 to 255, no leading zeros.
  - `PHONE`: optional `+country`, digit groups separated by space, dot or dash,
    10 to 15 digits in total.
- **Overlaps.** All candidates are ranked by detector priority, then length, then
  position, and accepted greedily if they do not overlap one already accepted. So a
  card number is not also reported as a phone number.
- **Vault.** The same value (after normalisation: emails lower-cased, digits only for
  cards, phones and SSNs, spaces removed from IBANs) always maps to the same
  placeholder. Numbering is per kind. The vault serialises to JSON and, when loaded
  again, continues numbering where it stopped.
- **Restore.** Every `[KIND_N]` in the reply is replaced from the vault. Placeholders
  the vault never issued (for example ones the model invented) are left in place and
  reported, and the CLI exits with code 2 so a pipeline can stop before sending.

## Setup

```bash
cd projects/2026-12-05-llm-pii-redactor
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package is stdlib only
python -m pytest -q
```

## Usage

Library:

```python
from redactkit.redactor import Redactor

r = Redactor()
safe = r.redact("Mail priya.n@example.com, card 4111 1111 1111 1111").text
# 'Mail [EMAIL_1], card [CREDIT_CARD_1]'
reply = call_your_llm(safe)          # the model only sees placeholders
final = r.restore(reply)
final.text, final.unknown_tokens
```

CLI (records are JSON lines with `id` and `text`; other fields are passed through):

```bash
python -m redactkit scan data/messages.jsonl
python -m redactkit redact data/messages.jsonl --output out/redacted.jsonl --vault out/vault.json
python -m redactkit restore data/replies.jsonl --output out/restored.jsonl --vault out/vault.json
```

`--kinds EMAIL,PHONE` limits detection to some kinds; `scan --fail-on-find` exits 1 if
anything is found, for use as a pre-commit or CI check on fixture files.

Output of `scan` on the bundled sample:

```
m1         EMAIL=1, PHONE=1
m2         CREDIT_CARD=1
m3         EMAIL=2
m4         IBAN=1, SSN=1
m5         IPV4=1, PHONE=1
m6         -
m7         -

5/7 records contain personal data
```

Message `m6` contains a card-shaped number that fails Luhn and an SSN-shaped number
in the 9xx area, so neither is flagged. Message `m5` shows a false positive: part of
a parcel tracking reference (`01 2345 6784`) matches the phone pattern. `restore` on
`replies.jsonl` fills in seven placeholders and reports `[EMAIL_7]`, which the vault
never issued, with exit code 2.

## Design decisions

- **Placeholders, not masking.** `[EMAIL_1]` keeps identity across mentions so the
  model can still reason ("send it to the same address"), and makes the reply
  reversible. Masking with `***` would lose both.
- **Validators over looser patterns.** Checksums (Luhn, mod-97) and range checks cut
  out many look-alike numbers such as order ids, at almost no cost.
- **Priority-based overlap resolution.** Specific, validated detectors (email, IBAN,
  card) outrank the broad phone pattern, so one value yields one placeholder.
- **One vault per run.** The CLI treats a file as one conversation. Use separate
  files (or separate `Redactor` objects) when different conversations must not share
  numbering.
- **Unknown placeholders are an error signal, not silently dropped.** A model that
  invents `[EMAIL_7]` would otherwise send a broken message to a customer.
- **Standard library only**, so it can run inside a proxy or a lambda with no extra
  dependencies.

## Limitations

- Detection is pattern based. It does not find names, street addresses, dates of
  birth or free-text identifiers; those need a named-entity model.
- The phone pattern is broad and produces false positives on grouped numbers such as
  tracking references (see `m5`), and it can miss phone formats from countries not
  written as digit groups. Precision and recall have not been measured on real data.
- Version strings like `1.2.3.4` are valid IPv4 shapes and are redacted.
- `SSN` follows US rules only; other national ids are not covered.
- If the input already contains text shaped like `[EMAIL_1]`, `redact` warns, but
  `restore` will still replace it. Choose input that does not contain such tokens.
- Restore needs the model to copy placeholders exactly. A model that rewrites
  `[EMAIL_1]` as `EMAIL_1` or `[email 1]` will not be restored; this is reported only
  when the result still has the `[KIND_N]` shape.
- `restore` returns the first-seen spelling of a value (for example the original
  casing of an email), not the spelling used in a later mention.
- The vault file holds the original personal data in plain text. Store it with the
  same care as the source data; `redactkit` does not encrypt it.
