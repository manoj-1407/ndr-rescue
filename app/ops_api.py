"""operator console api. cookie session, tenant taken from the session and never from the request.
operator actions go through the same machinery as the agent: state moves are checked by the state
machine, an operator message is created unreleased and shown only by outbound.release (so a stopped
customer is never messaged), and a write outcome is settled through repo.settle_intent."""
from __future__ import annotations

import logging
import os
import uuid

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import brands, crypto, db, metrics, ops_auth, outbound, poller, repo
from .states import IllegalTransition, State
from .tms_http import DEFAULT_BASE_URL, HttpTms
from .tms_port import TmsUnavailable

log = logging.getLogger("ops")
router = APIRouter(prefix="/api/ops")
COOKIE = "ops_session"


def get_conn():
    conn = db.connect(autocommit=False)
    try:
        yield conn
    finally:
        conn.close()


def operator(conn=Depends(get_conn), token: str | None = Cookie(default=None, alias=COOKIE)):
    s = ops_auth.session(conn, token)
    if s is None:
        raise HTTPException(401, "not signed in")
    return {"operator_id": s[0], "tenant_id": s[1]}


class Login(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=1, repr=False)


class Signup(BaseModel):
    email: str = Field(min_length=3, max_length=180)
    password: str = Field(min_length=10, max_length=200, repr=False)


class Text(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class Resolve(BaseModel):
    outcome: str = Field(pattern="^(confirmed|failed)$")


class BrandConfigIn(BaseModel):
    brand: str = Field(min_length=1, max_length=80)
    tone: str = Field(default="friendly", pattern="^(friendly|formal|concise)$")
    allowed_actions: list[str] = Field(default_factory=lambda: ["reattempt", "address_update", "prepaid", "rto"])
    languages: list[str] = Field(default_factory=lambda: ["en", "hinglish", "hi", "ta"])


def _case_id(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise HTTPException(404, "unknown case")


@router.post("/login")
def login(body: Login, request: Request, response: Response, conn=Depends(get_conn)):
    try:
        res = ops_auth.login(conn, body.email, body.password)
    except ops_auth.Locked:
        conn.commit()
        raise HTTPException(429, "too many attempts, try again later")
    conn.commit()
    if res is None:
        raise HTTPException(401, "wrong email or password")
    response.set_cookie(COOKIE, res[0], httponly=True, samesite="strict", secure=request.url.scheme == "https",
                        max_age=int(ops_auth.SESSION_TTL.total_seconds()))
    return {"ok": True}


@router.post("/signup", status_code=201)
def signup(body: Signup, request: Request, response: Response, conn=Depends(get_conn)):
    """Self-serve operator signup. Each new account gets its own isolated tenant so visitors
    never see another tenant's cases, brands, or encrypted TMS credentials."""
    import hashlib
    import psycopg

    email = body.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(422, "enter a valid email address")
    tenant_key = "signup:" + hashlib.sha256(email.encode()).hexdigest()
    try:
        tenant_id = repo.ensure_tenant(conn, tenant_key)
        ops_auth.create_operator(conn, tenant_id, email, body.password)
        res = ops_auth.login(conn, email, body.password)
        conn.commit()
    except ops_auth.WeakPassword:
        conn.rollback()
        raise HTTPException(422, "password must be at least 10 characters")
    except psycopg.errors.UniqueViolation:
        conn.rollback()
        raise HTTPException(409, "an account with this email already exists")
    if res is None:
        raise HTTPException(500, "could not create session")
    response.set_cookie(COOKIE, res[0], httponly=True, samesite="strict", secure=request.url.scheme == "https",
                        max_age=int(ops_auth.SESSION_TTL.total_seconds()))
    return {"ok": True, "tenant_id": tenant_id}


@router.post("/logout")
def logout(response: Response, conn=Depends(get_conn), token: str | None = Cookie(default=None, alias=COOKIE)):
    ops_auth.logout(conn, token)
    conn.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/me")
def me(op=Depends(operator)):
    return op


@router.get("/cases")
def cases(state: str | None = None, awb: str | None = None, needs_review: bool = False, limit: int = 50,
          offset: int = 0, op=Depends(operator), conn=Depends(get_conn)):
    if state is not None and state not in {s.value for s in State}:
        raise HTTPException(422, "unknown state")
    rows = repo.list_cases(conn, op["tenant_id"], state, awb, needs_review, limit, max(offset, 0))
    return {"cases": [{**r, "id": str(r["id"]), "updated_at": r["updated_at"].isoformat()} for r in rows]}


@router.get("/cases/{case_id}")
def case_detail(case_id: str, op=Depends(operator), conn=Depends(get_conn)):
    t, cid = op["tenant_id"], _case_id(case_id)
    try:
        info = repo.case_info(conn, t, cid)
    except repo.CaseNotFound:
        raise HTTPException(404, "unknown case")
    conv = conn.execute("SELECT id FROM conversations WHERE case_id = %s AND tenant_id = %s", (cid, t)).fetchone()
    msgs = repo.operator_messages(conn, t, conv["id"]) if conv else []
    return {
        "case": {**info, "id": case_id},
        "intents": [{**i, "id": str(i["id"]), "created_at": i["created_at"].isoformat(),
                     "closed_at": i["closed_at"].isoformat() if i["closed_at"] else None} for i in repo.case_intents(conn, t, cid)],
        "timeline": [{"at": e["at"].isoformat(), "kind": e["kind"], "actor": e["actor"], "data": e["data"]} for e in repo.timeline(conn, t, cid)],
        "messages": [{"seq": m["seq"], "direction": m["direction"], "author": m["author"], "text": m["text"],
                      "purged": m["text_purged_at"] is not None, "released": m["released_at"] is not None,
                      "withheld": m["withheld_at"] is not None, "reply_key": m["reply_key"]} for m in msgs],
    }


@router.get("/metrics")
def metrics_view(op=Depends(operator), conn=Depends(get_conn)):
    t = op["tenant_id"]
    return {
        "intents": metrics.intent_outcomes(conn, t),
        "cases_by_state": repo.state_counts(conn, t),
        "summary": metrics.case_summary(conn, t),
    }


@router.post("/cases/{case_id}/takeover")
def takeover(case_id: str, op=Depends(operator), conn=Depends(get_conn)):
    t, cid = op["tenant_id"], _case_id(case_id)
    try:
        repo.transition(conn, t, cid, State.ESCALATED, "operator", f"operator_{op['operator_id']}")
        conn.commit()
    except repo.CaseNotFound:
        raise HTTPException(404, "unknown case")
    except IllegalTransition:
        conn.rollback()
        raise HTTPException(409, "this case cannot be taken over from its current state")
    return {"state": "escalated"}


@router.post("/cases/{case_id}/message")
def send_message(case_id: str, body: Text, op=Depends(operator), conn=Depends(get_conn)):
    """a human message to the customer. only on a case the operator has taken over. it is accepted
    unreleased; the customer sees it through outbound.release like everything else."""
    t, cid = op["tenant_id"], _case_id(case_id)
    try:
        info = repo.case_info(conn, t, cid)
    except repo.CaseNotFound:
        raise HTTPException(404, "unknown case")
    if info["state"] != State.ESCALATED.value:
        raise HTTPException(409, "take the case over first")
    try:
        oid = outbound.queue(conn, t, cid, "operator", "operator_message")
        if not outbound.begin_dispatch(conn, t, oid):
            conn.rollback()
            raise HTTPException(409, "not sent: the customer has opted out")
        conn.commit()
        outbound.mark_accepted(conn, t, oid, body.text)
        conn.commit()
    except repo.OptedOut:
        conn.rollback()
        raise HTTPException(409, "not sent: the customer has opted out")
    return {"queued": True}


@router.post("/intents/{intent_id}/resolve")
def resolve(intent_id: str, body: Resolve, op=Depends(operator), conn=Depends(get_conn)):
    """a person decides a write the system could not verify. recorded as an operator outcome, counted
    separately from verified rescues."""
    t = op["tenant_id"]
    try:
        iid = uuid.UUID(intent_id)
        if body.outcome == "confirmed":
            repo.settle_intent(conn, t, iid, "confirmed", {"operator_id": op["operator_id"]}, via="operator")
        else:
            repo.settle_intent(conn, t, iid, "failed", {"operator_id": op["operator_id"]}, via="operator")
        conn.commit()
    except (ValueError, repo.IntentNotFound):
        conn.rollback()
        raise HTTPException(404, "unknown intent")
    except repo.IllegalIntentMove:
        conn.rollback()
        raise HTTPException(409, "only an intent waiting for review can be resolved by hand")
    return {"ok": True}


@router.post("/cases/{case_id}/close")
def close_case(case_id: str, op=Depends(operator), conn=Depends(get_conn)):
    t, cid = op["tenant_id"], _case_id(case_id)
    try:
        repo.transition(conn, t, cid, State.CLOSED, "operator", f"operator_{op['operator_id']}")
        conn.commit()
    except repo.CaseNotFound:
        raise HTTPException(404, "unknown case")
    except IllegalTransition:
        conn.rollback()
        raise HTTPException(409, "cannot close from this state")
    return {"state": "closed"}


# ---- G2: per-brand configuration ----------------------------------------------------------------

@router.get("/brands")
def list_brands_view(op=Depends(operator), conn=Depends(get_conn)):
    return {"brands": brands.list_brands(conn, op["tenant_id"])}


@router.put("/brands")
def upsert_brand_view(body: BrandConfigIn, op=Depends(operator), conn=Depends(get_conn)):
    try:
        saved = brands.upsert_brand(conn, op["tenant_id"], body.brand, body.tone, body.allowed_actions, body.languages)
        conn.commit()
    except ValueError as e:
        conn.rollback()
        raise HTTPException(422, str(e))
    return saved


@router.delete("/brands/{brand}")
def delete_brand_view(brand: str, op=Depends(operator), conn=Depends(get_conn)):
    ok = brands.delete_brand(conn, op["tenant_id"], brand)
    conn.commit()
    if not ok:
        raise HTTPException(404, "unknown brand config")
    return {"deleted": True}


# ---- active paginated NDR feed poll -------------------------------------------------------------

@router.post("/poll")
def poll_ndr_view(max_pages: int = 1, per_page: int = 25, op=Depends(operator), conn=Depends(get_conn)):
    t = op["tenant_id"]
    max_pages = max(1, min(max_pages, 5))
    per_page = max(1, min(per_page, 50))
    try:
        keyring = crypto.Keyring.from_env(os.environ)
        key = repo.load_credential(conn, t, keyring)
        conn.commit()
    except (crypto.CryptoConfigError, repo.NoCredential):
        raise HTTPException(503, "no tms credential stored for this tenant")
    client = HttpTms(key, base_url=os.environ.get("TMS_BASE_URL") or DEFAULT_BASE_URL)
    try:
        return poller.poll_open_ndrs(conn, t, client, max_pages=max_pages, per_page=per_page)
    except TmsUnavailable:
        raise HTTPException(503, "tms unavailable")
    finally:
        client.close()
