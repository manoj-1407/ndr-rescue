"""counts that must not flatter us. `rescued` is a write the tms read-back confirmed, for a
reschedule, address update or prepaid conversion. return-to-origin confirmations, outcomes a person
decided, unknowns and cases waiting for review are all counted elsewhere and never as rescued."""
from __future__ import annotations


def intent_outcomes(conn, tenant_id: int) -> dict:
    return dict(conn.execute(
        """SELECT
             count(*) FILTER (WHERE status = 'confirmed' AND confirmed_via = 'readback' AND kind <> 'rto') AS rescued,
             count(*) FILTER (WHERE status = 'confirmed' AND confirmed_via = 'readback' AND kind = 'rto')  AS rto_confirmed,
             count(*) FILTER (WHERE status = 'confirmed' AND confirmed_via = 'operator')                   AS operator_resolved,
             count(*) FILTER (WHERE status IN ('sent','unknown'))                                          AS unconfirmed,
             count(*) FILTER (WHERE status = 'needs_review')                                               AS needs_review,
             count(*) FILTER (WHERE status = 'failed')                                                     AS failed
           FROM intents WHERE tenant_id = %s""", (tenant_id,)).fetchone())
