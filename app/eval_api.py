"""the two endpoints the automated evaluator calls. routes and shapes are fixed by the brief:

  POST /api/eval/conversations                {"awb", "tms_api_key"} -> {"conversation_id", "messages": [{"text"}]}
  POST /api/eval/conversations/{id}/messages  {"text"}               -> {"messages": [{"text"}]}

this is a stub. there is no agent behind it yet and no tms call, because the tms docs are not
available. what is real: the contract, the flag gating, key handling (hashed on arrival, never
logged or stored raw) and the deterministic stop path from policy.is_opt_out.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .policy import is_opt_out

log = logging.getLogger("eval")
router = APIRouter(prefix="/api/eval")

PLACEHOLDER = "[stub] the delivery agent is not connected yet."
OPT_OUT_ACK = "You have been opted out. We will not message you again."


class StartRequest(BaseModel):
    awb: str = Field(min_length=1)
    tms_api_key: str = Field(min_length=1)


class MessageRequest(BaseModel):
    text: str


class Msg(BaseModel):
    text: str


class StartResponse(BaseModel):
    conversation_id: str
    messages: list[Msg]


class ReplyResponse(BaseModel):
    messages: list[Msg]


# stub state only. the real version keeps this in postgres (cases, events).
_lock = threading.Lock()
_conversations: dict[str, dict] = {}


def key_hash(tms_api_key: str) -> str:
    return hashlib.sha256(tms_api_key.encode()).hexdigest()


@router.post("/conversations", response_model=StartResponse)
def start(body: StartRequest) -> StartResponse:
    cid = str(uuid.uuid4())
    with _lock:
        _conversations[cid] = {"awb": body.awb, "tenant": key_hash(body.tms_api_key), "opted_out": False}
    log.info("conversation started id=%s", cid)  # never the key, never the awb body
    return StartResponse(conversation_id=cid, messages=[Msg(text=PLACEHOLDER)])


@router.post("/conversations/{conversation_id}/messages", response_model=ReplyResponse)
def message(conversation_id: str, body: MessageRequest) -> ReplyResponse:
    with _lock:
        conv = _conversations.get(conversation_id)
        if conv is None:
            raise HTTPException(404, "unknown conversation")
        if conv["opted_out"]:
            return ReplyResponse(messages=[])  # after stop we send nothing, ever
        if is_opt_out(body.text):
            conv["opted_out"] = True
            return ReplyResponse(messages=[Msg(text=OPT_OUT_ACK)])
    return ReplyResponse(messages=[Msg(text=PLACEHOLDER)])
