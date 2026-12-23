"""the two endpoints the automated evaluator calls. routes and shapes are fixed by the brief:

  POST /api/eval/conversations                {"awb", "tms_api_key"} -> {"conversation_id", "messages": [{"text"}]}
  POST /api/eval/conversations/{id}/messages  {"text"}               -> {"messages": [{"text"}]}

everything behind them is the real conversation service. the text returned is exactly what
outbound.release() released in that turn, nothing else. the tms key is wrapped in a Secret on arrival,
stored encrypted, looked up by HMAC, and never logged.
"""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import repo
from .crypto import CryptoConfigError, Secret
from .service import AwbNotFound, Service, TmsDown
from .tms_port import TmsNotConfigured

log = logging.getLogger("eval")
router = APIRouter(prefix="/api/eval")


class StartRequest(BaseModel):
    awb: str = Field(min_length=1)
    tms_api_key: str = Field(min_length=1, repr=False)


class MessageRequest(BaseModel):
    text: str


class Msg(BaseModel):
    text: str


class StartResponse(BaseModel):
    conversation_id: str
    messages: list[Msg]


class ReplyResponse(BaseModel):
    messages: list[Msg]


def get_service(request: Request) -> Service:
    """tests override this dependency. in the app the service is built once, on first use, so a
    missing key fails the request with a config error id instead of keeping the process from starting."""
    svc = getattr(request.app.state, "service", None)
    if svc is None:
        from .wiring import build_service
        try:
            svc = request.app.state.service = build_service(settings=request.app.state.settings)
        except CryptoConfigError as e:
            log.error("service not configured: %s", str(e).split(":")[0])
            raise HTTPException(503, "not configured") from None
    return svc


@router.post("/conversations", response_model=StartResponse)
def start(body: StartRequest, svc: Service = Depends(get_service)) -> StartResponse:
    try:
        cid, texts = svc.start(body.awb, Secret(body.tms_api_key))
    except AwbNotFound:
        raise HTTPException(404, "unknown awb")
    except (TmsDown, TmsNotConfigured):
        raise HTTPException(503, "tms unavailable")
    log.info("conversation started id=%s", cid)
    return StartResponse(conversation_id=cid, messages=[Msg(text=t) for t in texts])


@router.post("/conversations/{conversation_id}/messages", response_model=ReplyResponse)
def message(conversation_id: str, body: MessageRequest, svc: Service = Depends(get_service)) -> ReplyResponse:
    try:
        cid = uuid.UUID(conversation_id)
    except ValueError:
        raise HTTPException(404, "unknown conversation")
    try:
        texts = svc.message(cid, body.text)
    except repo.ConversationNotFound:
        raise HTTPException(404, "unknown conversation")
    except (TmsDown, TmsNotConfigured):
        raise HTTPException(503, "tms unavailable")
    return ReplyResponse(messages=[Msg(text=t) for t in texts])
