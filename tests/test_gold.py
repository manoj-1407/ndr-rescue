"""the supplied gold conversations and our held-out paraphrases, through the real service.
gold needs the unzipped pack (NDR_PACK_DIR); paraphrases live in the repo. the floors are regression
guards, not claims: the gold set is templated and the rule interpreter is tuned to it."""
import os
from pathlib import Path

import pytest

from app import evalharness

PACK = os.environ.get("NDR_PACK_DIR")
HERE = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(not PACK, reason="set NDR_PACK_DIR to the unzipped dellivery pack")
def test_gold_conversations(tmp_path):
    rep = evalharness.run(str(Path(PACK) / "sample_conversations.jsonl"), str(tmp_path))
    assert rep["conversations"] == 300
    assert rep["duplicate_writes"] == 0 and rep["false_rescues"] == 0 and rep["wrong_writes"] == 0
    assert rep["writes_before_confirmation"] == 0
    assert rep["action_accuracy_pct"] >= 98, rep["failures"][:3]


def test_paraphrases_never_write_unconfirmed_or_wrongly(tmp_path):
    rep = evalharness.run(str(HERE / "eval" / "paraphrases.jsonl"), str(tmp_path))
    assert rep["duplicate_writes"] == 0 and rep["false_rescues"] == 0 and rep["wrong_writes"] == 0
    assert rep["writes_before_confirmation"] == 0
    assert rep["action_accuracy_pct"] >= 85, rep["failures"]
