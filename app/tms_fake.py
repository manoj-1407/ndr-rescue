"""an in-memory tms for tests and local runs. it can lose responses, fail before or after applying,
show a write late, forget idempotency keys, and fail reads, so the executor is tested against the
awkward cases the brief describes. it implements app.tms_port.TmsPort and nothing about the real api."""
from __future__ import annotations

import threading

from .tms_port import IntentRequest, ReadResult, Verdict, WriteOutcome, WriteResult


class FakeTms:
    def __init__(self, write_plan=(), read_plan=(), visible_after_reads: int = 0):
        self.write_plan, self.read_plan = list(write_plan), list(read_plan)
        self.visible_after_reads = visible_after_reads
        self._lock = threading.Lock()
        self.applied: dict[str, int] = {}          # idempotency key -> reads since applied
        self.write_calls: list[str] = []
        self.read_calls: list[str] = []
        self.writes_applied = 0                    # real applications, duplicates included

    def expire_keys(self) -> None:
        """the tms forgets its idempotency keys: a repeated write would now be applied a second time."""
        with self._lock:
            self._seen_forgotten = True

    _seen_forgotten = False

    def _apply(self, key: str) -> None:
        if key in self.applied and not self._seen_forgotten:
            return                                  # deduped by key
        self.applied[key] = 0
        self.writes_applied += 1

    def write(self, request: IntentRequest) -> WriteResult:
        with self._lock:
            key = request.idempotency_key
            self.write_calls.append(key)
            behaviour = self.write_plan.pop(0) if self.write_plan else "ok"
            if behaviour == "ok":
                self._apply(key)
                return WriteResult(WriteOutcome.ACCEPTED, 200)
            if behaviour == "lost_response":       # applied, but the answer never arrived
                self._apply(key)
                return WriteResult(WriteOutcome.UNKNOWN, None, "timeout")
            if behaviour == "error_before":        # 500, nothing applied
                return WriteResult(WriteOutcome.UNKNOWN, 500, "server_error")
            if behaviour == "error_after":         # 500, but the write happened
                self._apply(key)
                return WriteResult(WriteOutcome.UNKNOWN, 500, "server_error")
            if behaviour == "throttled":
                return WriteResult(WriteOutcome.UNKNOWN, 429, "rate_limited")
            if behaviour == "reject":              # definitive refusal
                return WriteResult(WriteOutcome.REJECTED, 422, "unserviceable")
            raise AssertionError(f"unknown behaviour {behaviour}")

    def read_back(self, request: IntentRequest) -> ReadResult:
        with self._lock:
            key = request.idempotency_key
            self.read_calls.append(key)
            behaviour = self.read_plan.pop(0) if self.read_plan else "normal"
            if behaviour in ("timeout", "error"):
                return ReadResult(Verdict.INCONCLUSIVE, behaviour)
            if key not in self.applied:
                return ReadResult(Verdict.ABSENT)
            self.applied[key] += 1
            if self.applied[key] <= self.visible_after_reads:   # eventual consistency
                return ReadResult(Verdict.ABSENT)
            return ReadResult(Verdict.PRESENT)
