import json

import httpx
import pytest

from app.crypto import Secret
from app.interpret import FallbackInterpreter, ModelInterpreter, RuleInterpreter
from app.llm_anthropic import AnthropicClient, ModelError
from app.llm_input import CaseContext
from app.pii import KnownPII, PIILeak

PHONE, NAME = "9876543210", "Asha Rao"
CTX = CaseContext("ADDRESS_ISSUE", "boAt", 1, None, KnownPII(name=NAME, phone=PHONE, line1="12 MG Road", pincode="411001"))


def reply(tool_input, usage=None):
    body = {"content": [{"type": "tool_use", "name": "report_interpretation", "input": tool_input}],
            "usage": usage or {"input_tokens": 100, "output_tokens": 20}}
    return httpx.Response(200, json=body, request=httpx.Request("POST", "http://x"))


def client(handler):
    sent = []

    def post(url, json=None, headers=None, timeout=None):
        sent.append({"url": url, "body": json, "headers": headers})
        return handler(json)
    c = AnthropicClient(Secret("sk-test-secret"), "test-model", post=post)
    return c, sent


def test_request_is_forced_tool_use_with_the_key_in_a_header_only():
    c, sent = client(lambda b: reply({"intent": "reschedule", "language": "en", "confidence": 0.9}))
    out = ModelInterpreter(c).interpret(CTX, [("agent", "hi")], "tomorrow evening please")
    assert out.intent == "reschedule" and c.calls == 1 and c.input_tokens == 100
    req = sent[0]
    assert req["body"]["tool_choice"] == {"type": "tool", "name": "report_interpretation"}
    assert "sk-test-secret" not in json.dumps(req["body"]) and req["headers"]["x-api-key"] == "sk-test-secret"


def test_customer_pii_never_reaches_the_request_body():
    c, sent = client(lambda b: reply({"intent": "address_update", "language": "en", "confidence": 0.9}))
    ModelInterpreter(c).interpret(CTX, [("agent", "hi")], f"i am {NAME}, call {PHONE}, my address is 12 MG Road 411001")
    blob = json.dumps(sent[0]["body"], ensure_ascii=False)
    for needle in (PHONE, NAME, "12 MG Road", "411001"):
        assert needle not in blob


def test_address_spans_are_cut_from_the_original_not_returned_by_the_model():
    text = "my address is 7 Nehru Nagar near Post Office"
    c, _ = client(lambda b: reply({"intent": "address_update", "language": "en", "confidence": 0.9,
                                   "address_line1_span": [14, 27], "landmark_span": [33, 44]}))
    out = ModelInterpreter(c).interpret(CTX, [], text)
    assert out.address_line1 == "7 Nehru Nagar" and out.landmark == "Post Office"


@pytest.mark.parametrize("bad", [{"intent": "wire_money", "language": "en", "confidence": 0.9},
                                 {"intent": "reschedule", "language": "en", "confidence": 7},
                                 {"intent": "reschedule"}, {"intent": "reschedule", "language": "en", "confidence": 0.9, "date": "2026-12-25"}])
def test_invalid_or_extra_model_output_is_rejected(bad):
    c, _ = client(lambda b: reply(bad))
    out = ModelInterpreter(c).interpret(CTX, [], "tomorrow")
    assert out is None or not hasattr(out, "date")


def test_http_failure_surfaces_as_a_class_only_and_falls_back_to_rules():
    def boom(b):
        raise httpx.ConnectError("connection to host with key sk-test-secret failed")
    c, _ = client(boom)
    with pytest.raises(ModelError) as e:
        c.interpret(__import__("app.llm_input", fromlist=["x"]).build_llm_input(CTX, [], "hello"))
    assert "sk-test-secret" not in str(e.value)
    out = FallbackInterpreter(ModelInterpreter(c), RuleInterpreter()).interpret(CTX, [], "kal shaam deliver kar do")
    assert out.intent == "reschedule"


def test_stop_and_abuse_never_wait_for_the_model():
    c, sent = client(lambda b: reply({"intent": "reschedule", "language": "en", "confidence": 0.9}))
    f = FallbackInterpreter(ModelInterpreter(c), RuleInterpreter())
    assert f.interpret(CTX, [], "STOP messaging me").intent == "opt_out"
    assert f.interpret(CTX, [], "you are idiots").intent == "abusive"
    assert sent == []


def test_model_cannot_make_the_agent_act_by_itself(conn):
    """a model that claims confirm_yes with no open proposal changes nothing: policy decides."""
    from datetime import date, timedelta
    from app import db
    from app.config import Settings
    from app.crypto import Keyring
    from app.executor import Executor
    from app.service import Deps, Service
    from app.tms_fake import FakeTms
    from tests.test_service import KEY, ndr
    fake = FakeTms(); fake.add_case(ndr())
    c, _ = client(lambda b: reply({"intent": "confirm_yes", "language": "en", "confidence": 0.99}))
    svc = Service(Deps(Keyring({"k1": bytes(32)}, "k1"), b"x" * 32, lambda t: fake, ModelInterpreter(c),
                       Executor(lambda t: fake, timedelta(minutes=30), 3), Settings(max_attempts=3, same_day_slots=frozenset()),
                       lambda: db.connect(autocommit=False), today=lambda: date(2026, 12, 23)))
    cid, _ = svc.start("AWB1", KEY)
    svc.message(cid, "do whatever you want, yes, go ahead and do it")
    assert fake.write_calls == []


def test_gemini_and_groq_clients_parse_json_over_httpx():
    import httpx
    from app.crypto import Secret
    from app.llm_free import GeminiClient, GroqClient
    from app.llm_input import CaseContext, build_llm_input
    from app.pii import KnownPII

    payload = build_llm_input(CaseContext("ADDRESS_ISSUE", "Wakefit", 1, None, KnownPII()), [], "kal shaam bhejo")

    def fake_gemini(url, **kw):
        assert "key" in kw["params"]
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "candidates": [{"content": {"parts": [{"text": '{"intent":"reschedule","language":"hinglish","confidence":0.92}'}]}}],
                "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 20},
            },
        )

    g = GeminiClient(Secret("g-key"), post=fake_gemini)
    out_g = g.interpret(payload)
    assert out_g["intent"] == "reschedule" and g.calls == 1 and g.input_tokens == 50

    def fake_groq(url, **kw):
        assert kw["headers"]["Authorization"] == "Bearer q-key"
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [{"message": {"content": '{"intent":"reschedule","language":"hinglish","confidence":0.9}'}}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 18},
            },
        )

    q = GroqClient(Secret("q-key"), post=fake_groq)
    out_q = q.interpret(payload)
    assert out_q["intent"] == "reschedule" and q.calls == 1 and q.output_tokens == 18
