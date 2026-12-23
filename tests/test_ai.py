from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from google.genai import errors

from pipeline.ai import MAX_ATTEMPTS, AnalysisError, GeminiAnalyzer, RateLimiter, ServiceUnavailable
from pipeline.loader import load_claims, load_policy
from pipeline.runner import run

ROOT = Path(__file__).parent.parent
POLICY = load_policy(ROOT / "policy.toml")
CLAIM = load_claims(ROOT / "data/claims.csv")[31]  # bus ticket, 12 EUR
ANSWER = """{
  "vendor": "AutoLinija Sever d.o.o.", "document_number": "81896/2026",
  "is_credit_note": false, "currency": "EUR", "total": 12.0,
  "line_items": [{"description": "Ticket", "amount": 12.0, "category": "transport",
    "is_alcohol": false, "is_personal": false, "transport_type": "public", "nights": 0}],
  "is_client_meal": false, "client_name": "", "purpose_analysis": "",
  "purpose_status": "clear", "purpose_reason": "Bus ticket to a client meeting"
}"""


class FakeClient:
    """Plays back a list of answers and errors instead of calling Gemini."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = 0
        self.models = SimpleNamespace(generate_content=self._reply)

    def _reply(self, **_):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(text=reply)


def api_error(code, *details):
    return errors.APIError(code, {"error": {"message": "failed", "details": list(details)}})


def analyzer_for(client, sleeps=None, cache_dir=None):
    sleep = (sleeps if sleeps is not None else []).append
    limiter = RateLimiter(60, sleep=lambda _: None)
    return GeminiAnalyzer(client, "model", POLICY, limiter, cache_dir, sleep)


def test_recovers_from_temporary_errors():
    client = FakeClient(
        api_error(503), httpx2.ReadTimeout("slow"), "not json", api_error(429), ANSWER
    )
    assert analyzer_for(client).analyze(CLAIM, b"pdf").total == 12
    assert client.calls == 5


def test_waits_as_long_as_the_api_asks():
    sleeps = []
    client = FakeClient(api_error(429, {"retryDelay": "42s"}), ANSWER)
    analyzer_for(client, sleeps).analyze(CLAIM, b"pdf")
    assert sleeps == [42]


def test_gives_up_after_the_last_attempt():
    client = FakeClient(*[api_error(503)] * MAX_ATTEMPTS)
    with pytest.raises(AnalysisError):
        analyzer_for(client).analyze(CLAIM, b"pdf")


@pytest.mark.parametrize(
    "error",
    [
        api_error(400, {"reason": "API_KEY_INVALID"}),
        api_error(403),
        api_error(429, {"quotaId": "GenerateRequestsPerDayPerProject"}),
    ],
)
def test_stops_when_no_request_can_succeed(error):
    client = FakeClient(error)
    with pytest.raises(ServiceUnavailable):
        analyzer_for(client).analyze(CLAIM, b"pdf")
    assert client.calls == 1


def test_answers_are_cached(tmp_path):
    client = FakeClient(ANSWER)
    analyzer = analyzer_for(client, cache_dir=tmp_path)
    assert analyzer.analyze(CLAIM, b"pdf") == analyzer.analyze(CLAIM, b"pdf")
    assert client.calls == 1


def test_rate_limiter_spaces_requests():
    now = [100.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(12, clock=lambda: now[0], sleep=sleep)
    for _ in range(3):
        limiter.wait()
    assert sleeps == [5, 5]


def test_a_failed_document_does_not_stop_the_run(tmp_path):
    documents = ROOT / "data/documents"
    client = FakeClient(api_error(400), ANSWER)
    results = run([CLAIM, CLAIM_COPY], documents, POLICY, analyzer_for(client))
    assert [r.decision for r in results] == ["MANUAL_REVIEW", "MANUAL_REVIEW"]
    assert "could not process" in results[0].reasoning
    assert "also submitted in claim 32" in results[1].reasoning

    missing = run([CLAIM], tmp_path, POLICY, analyzer_for(FakeClient()))
    assert "could not be opened" in missing[0].reasoning


CLAIM_COPY = type(CLAIM)(**{**vars(CLAIM), "id": "99"})
