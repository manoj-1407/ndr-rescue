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


def case_summary(conn, tenant_id: int) -> dict:
    """high-level M5 ops metrics: contacted, resolved, rescued %, median time to resolve, opt-outs."""
    row = conn.execute(
        """SELECT
             count(*) AS total_cases,
             count(*) FILTER (WHERE state <> 'detected') AS contacted,
             count(*) FILTER (WHERE state = 'resolved') AS resolved,
             count(*) FILTER (WHERE opted_out) AS opted_out,
             percentile_cont(0.5) WITHIN GROUP (
               ORDER BY EXTRACT(EPOCH FROM (updated_at - created_at))
             ) FILTER (WHERE state IN ('resolved', 'rto_confirmed')) AS median_resolve_seconds
           FROM cases WHERE tenant_id = %s""", (tenant_id,)).fetchone()
    intents = intent_outcomes(conn, tenant_id)
    total = int(row["total_cases"] or 0)
    rescued = int(intents["rescued"] or 0)
    return {
        "total_cases": total,
        "contacted": int(row["contacted"] or 0),
        "resolved": int(row["resolved"] or 0),
        "opted_out": int(row["opted_out"] or 0),
        "rescued_pct": round(100.0 * rescued / total, 1) if total else 0.0,
        "median_resolve_seconds": round(float(row["median_resolve_seconds"]), 1) if row["median_resolve_seconds"] is not None else None,
    }
