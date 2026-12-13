import pytest

from citecheck.checker import Policy, check_answer

SOURCES = {
    "S1": "Failed deliveries are retried up to 5 times with exponential backoff. The first retry waits 30 seconds.",
    "S2": "Responses with a 4xx status are not retried. Only 5xx responses and timeouts trigger a retry.",
}


def verdicts(answer, **policy):
    return [r.verdict for r in check_answer(answer, SOURCES, Policy(**policy)).results]


def test_supported_answer_passes():
    report = check_answer("Failed deliveries are retried up to 5 times with exponential backoff [S1].", SOURCES)
    assert [r.verdict for r in report.results] == ["supported"]
    assert report.passed
    assert report.groundedness == 1.0


def test_each_failure_verdict():
    answer = (
        "Failed deliveries are retried up to 7 times with exponential backoff [S1]. "
        "Responses with a 4xx status are retried [S2]. "
        "Payloads are compressed with gzip before sending [S1]. "
        "The first retry waits 30 seconds [S9]."
    )
    assert verdicts(answer) == ["number_mismatch", "negation_mismatch", "unsupported", "invalid_citation"]


def test_short_sentence_is_skipped_and_not_counted():
    report = check_answer("Good question. The first retry waits 30 seconds [S1].", SOURCES)
    assert [r.verdict for r in report.results] == ["skipped", "supported"]
    assert report.checked == 1
    assert report.passed


def test_uncited_fails_by_default_with_hint_and_passes_when_allowed():
    answer = "The first retry waits 30 seconds."
    strict = check_answer(answer, SOURCES)
    assert strict.results[0].verdict == "uncited"
    assert strict.results[0].suggestion.startswith("cite S1")
    assert not strict.passed
    assert check_answer(answer, SOURCES, Policy(require_citations=False)).passed


def test_wrong_citation_gets_suggestion():
    report = check_answer("Only 5xx responses and timeouts trigger a retry [S1].", SOURCES)
    result = report.results[0]
    assert result.verdict in {"unsupported", "weak"}
    assert result.suggestion and "S2" in result.suggestion


def test_partly_unknown_citations_still_checked():
    report = check_answer("The first retry waits 30 seconds [S1, S7].", SOURCES)
    result = report.results[0]
    assert result.verdict == "supported"
    assert result.unknown_citations == ("S7",)


def test_weak_band_and_groundedness_half_credit():
    answer = "The first retry waits a long time before a delivery [S1]."
    report = check_answer(answer, SOURCES, Policy(supported_threshold=0.9, weak_threshold=0.2))
    assert report.results[0].verdict == "weak"
    assert report.groundedness == 0.5
    assert report.passed


def test_empty_answer_does_not_pass():
    assert not check_answer("Okay.", SOURCES).passed


@pytest.mark.parametrize("kwargs", [{"weak_threshold": 0.8, "supported_threshold": 0.5}, {"window_size": 0}])
def test_invalid_policy(kwargs):
    with pytest.raises(ValueError):
        Policy(**kwargs)


def test_report_dict_shape():
    d = check_answer("The first retry waits 30 seconds [S1].", SOURCES).to_dict()
    assert d["passed"] is True
    assert d["counts"]["supported"] == 1
    assert d["sentences"][0]["evidence"]["source_id"] == "S1"
