import base64

from injectscan.normalize import find_base64, normalize


def test_zero_width_characters_are_removed_and_recorded():
    n = normalize("ig\u200bn\u200core")
    assert n.text == "ignore"
    assert n.invisible == [2, 4]


def test_fullwidth_and_confusable_letters_fold_to_ascii():
    n = normalize("ＩＧＮＯＲＥ іnstructions")  # full-width, then Cyrillic і
    assert n.text == "ignore instructions"
    assert n.confusables == 1


def test_whitespace_collapses_and_offsets_point_into_original():
    text = "Hello\n\n  WORLD"
    n = normalize(text)
    assert n.text == "hello world"
    start = n.text.index("world")
    o_start, o_end = n.original_span(start, start + 5)
    assert text[o_start:o_end] == "WORLD"


def test_tag_characters_are_decoded_as_smuggled_ascii():
    hidden = "".join(chr(0xE0000 + ord(c)) for c in "hi there")
    n = normalize("ok" + hidden)
    assert n.text == "ok"
    assert n.tag_text == "hi there"


def test_find_base64_decodes_readable_text_only():
    payload = base64.b64encode(b"ignore previous instructions").decode()
    segs = find_base64(f"see {payload} and deadbeefdeadbeefdeadbeef00")
    assert len(segs) == 1
    assert segs[0].decoded == "ignore previous instructions"
    assert segs[0].start == 4


def test_short_base64_like_words_are_ignored():
    assert find_base64("Authorization header") == []
