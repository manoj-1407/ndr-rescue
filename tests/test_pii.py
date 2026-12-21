import io
import logging

import pytest

from app.llm_input import CaseContext, build_llm_input
from app.pii import (
    KnownPII, PIILeak, RedactingFilter, assert_clean, find_leaks, pii_scope, scrub, tokenise,
)

KNOWN = KnownPII(
    name="Kavya Sharma",
    phone="9167021521",
    line1="108, Civil Lines",
    city="Mumbai",
    pincode="400013",
)


@pytest.mark.parametrize("text", [
    "call me on 9876543210",
    "my number is +91 98765 43210",
    "+91-9876543210 pe call karo",
    "09876543210",
    "नंबर 98765-43210 है",
])
def test_phone_formats_are_masked(text):
    m = tokenise(text)
    assert "[PHONE_1]" in m.text
    assert not any(ch.isdigit() for ch in m.text.replace("[PHONE_1]", "").replace("_1", ""))


def test_the_customers_own_phone_is_masked_even_in_odd_formatting():
    m = tokenise("pehle wala number 91 67021 521 band hai", KNOWN)
    assert "67021" not in m.text


def test_name_and_existing_address_are_masked():
    m = tokenise("Hi I am kavya sharma, delivery to 108, Civil Lines mumbai 400013 failed", KNOWN)
    for raw in ("kavya", "sharma", "108", "Civil", "mumbai", "400013"):
        assert raw.lower() not in m.text.lower(), (raw, m.text)
    assert "[NAME_" in m.text and "[ADDR_1]" in m.text and "[PIN_1]" in m.text


def test_every_5_to_7_digit_run_is_a_pin_token_including_the_wrong_ones():
    # gold rows send "41102" (5 digits) first and "411021" next; the model sees tokens for both
    m = tokenise("pincode 41102, sorry 411021")
    assert m.text == "pincode [PIN_1], sorry [PIN_2]"
    assert m.tokens["[PIN_1]"] == "41102" and m.tokens["[PIN_2]"] == "411021"


def test_repeated_value_reuses_its_token():
    assert tokenise("411021 yes 411021").text == "[PIN_1] yes [PIN_1]"


def test_short_numbers_stay():
    assert tokenise("Flat 302, Sector 21").text == "Flat 302, Sector 21"


def test_masked_text_maps_back_to_original_spans():
    original = "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 560038"
    m = tokenise(original)
    start = m.text.index("Flat 302")
    end = m.text.index(", SBI")
    assert m.original_slice(start, end) == "Flat 302, Shanti Apartments, Sector 21"
    s2 = m.text.index("SBI ATM")
    assert m.original_slice(s2, s2 + len("SBI ATM")) == "SBI ATM"


def test_span_touching_a_token_is_widened_to_the_whole_original_value():
    m = tokenise("phone 9876543210 ok")
    start = m.text.index("[PHONE_1]") + 2  # inside the token
    got = m.original_slice(start, start + 3)
    assert got == "9876543210"


def test_span_must_stay_inside_the_text():
    with pytest.raises(ValueError):
        tokenise("hello").original_slice(0, 99)


def test_masked_repr_hides_the_original():
    m = tokenise("call 9876543210", KNOWN)
    assert "9876543210" not in repr(m)


def test_guard_raises_without_printing_the_value():
    with pytest.raises(PIILeak) as e:
        assert_clean("deliver to 108, Civil Lines", KNOWN)
    assert "108" not in str(e.value) and "addr" in str(e.value)
    assert find_leaks("kavya", KNOWN) == ["name"]
    assert find_leaks("9167021521", KNOWN) == ["phone", "phone_pattern"]
    assert find_leaks("nothing here", KNOWN) == []


CTX = CaseContext("ADDRESS_ISSUE", "Plum", 2, "hi", KNOWN)


def test_prompt_never_contains_phone_name_or_existing_address():
    history = [
        ("agent", "Hi Kavya Sharma, your parcel for 108, Civil Lines, Mumbai 400013 could not be delivered"),
        ("customer", "call me on 9167021521"),
    ]
    p = build_llm_input(CTX, history, "address galat hai, pincode 411021")
    everything = "\n".join([p.system, p.context, *(t for _, t in p.history), p.message.text])
    for raw in ("Kavya", "Sharma", "108", "Civil Lines", "400013", "9167021521", "411021"):
        assert raw not in everything, raw
    assert "[PIN_1]" in p.message.text


def test_prompt_builder_refuses_if_a_leak_slips_past_tokenising(monkeypatch):
    import app.llm_input as li

    # a tokeniser that fails to mask: the guard must still stop the payload
    class Leaky:
        text = "kavya lives at 108, Civil Lines"
    monkeypatch.setattr(li, "tokenise", lambda text, known=None: Leaky())
    with pytest.raises(PIILeak):
        li.build_llm_input(CTX, [], "hi")


class FakeLLM:
    def __init__(self):
        self.seen = []

    def interpret(self, payload):
        self.seen.append(payload)
        return {"intent": "address_update"}


def test_a_fake_client_only_ever_receives_masked_payloads():
    llm = FakeLLM()
    llm.interpret(build_llm_input(CTX, [], "meri phone 9167021521 hai"))
    assert find_leaks(llm.seen[0].message.text, KNOWN) == []


def _capture():
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.addFilter(RedactingFilter())
    lg = logging.getLogger("pii-test")
    lg.handlers = [h]
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    return lg, buf


def test_logs_never_contain_phone_numbers():
    lg, buf = _capture()
    lg.info("customer said %s", "ping me on 9876543210 or +91 91234 56789")
    lg.info("email a.b@example.com")
    out = buf.getvalue()
    for raw in ("9876543210", "91234 56789", "a.b@example.com"):
        assert raw not in out


def test_logs_scrub_existing_address_inside_a_case_scope():
    lg, buf = _capture()
    with pii_scope(KNOWN):
        lg.info("failed delivery to %s for %s", "108, Civil Lines", "Kavya")
    out = buf.getvalue()
    assert "Civil" not in out and "Kavya" not in out and "108" not in out


def test_exception_text_is_scrubbed_too():
    lg, buf = _capture()
    try:
        raise ValueError("bad phone 9876543210")
    except ValueError as e:
        lg.error("failed: %s", e)
    assert "9876543210" not in buf.getvalue()


def test_scrub_without_scope_still_masks_phones():
    assert "9876543210" not in scrub("x 9876543210 y")
