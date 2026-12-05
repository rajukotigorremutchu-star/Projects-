from redactkit.redactor import Redactor, Vault


def test_same_value_gets_same_token_across_formats():
    r = Redactor()
    out = r.redact("A@Example.com, a@example.com, 4111-1111-1111-1111, 4111111111111111").text
    assert out == "[EMAIL_1], [EMAIL_1], [CREDIT_CARD_1], [CREDIT_CARD_1]"


def test_distinct_values_get_numbered_tokens():
    r = Redactor()
    assert r.redact("x@a.com y@a.com").text == "[EMAIL_1] [EMAIL_2]"


def test_vault_is_shared_across_calls():
    r = Redactor()
    r.redact("first x@a.com")
    assert r.redact("again x@a.com and y@a.com").text == "again [EMAIL_1] and [EMAIL_2]"


def test_round_trip_restores_original_text():
    r = Redactor()
    text = "Call +1 415-555-0132 or mail p@example.com from 192.0.2.10."
    assert r.restore(r.redact(text).text).text == text


def test_restore_reports_unknown_tokens_and_leaves_them():
    r = Redactor()
    r.redact("x@a.com")
    res = r.restore("[EMAIL_1] and [EMAIL_2] and [EMAIL_2]")
    assert res.text == "x@a.com and [EMAIL_2] and [EMAIL_2]"
    assert res.restored == 1
    assert res.unknown_tokens == ["[EMAIL_2]"]


def test_multi_word_kind_tokens_restore():
    r = Redactor()
    red = r.redact("card 5500 0000 0000 0004").text
    assert red == "card [CREDIT_CARD_1]"
    assert r.restore(red).text == "card 5500 0000 0000 0004"


def test_warns_when_input_contains_placeholder_text():
    res = Redactor().redact("literal [EMAIL_1] in input")
    assert len(res.warnings) == 1


def test_vault_json_round_trip_continues_numbering():
    r = Redactor()
    r.redact("x@a.com y@a.com")
    r2 = Redactor(vault=Vault.from_json(r.vault.to_json()))
    assert r2.redact("y@a.com z@a.com").text == "[EMAIL_2] [EMAIL_3]"


def test_counts():
    res = Redactor().redact("x@a.com y@a.com 192.0.2.1")
    assert res.counts() == {"EMAIL": 2, "IPV4": 1}
