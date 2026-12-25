"""a per-key request budget in front of any TmsPort. the kick-off call said the sandbox allows a fixed
number of requests per minute per key, so each tenant gets its own bucket.

when the bucket is empty the call waits for a token up to `max_wait`. if it still cannot go, nothing
is sent and the result says so in the port's own terms: a write comes back UNKNOWN (429, local) and
the executor's normal read-back and same-key retry rules apply, a read comes back INCONCLUSIVE. a
write that was never sent is never reported as rejected."""
from __future__ import annotations

import threading
import time
from typing import Callable

from .tms_port import IntentRequest, NdrCase, ReadResult, TmsPort, TmsUnavailable, Verdict, WriteOutcome, WriteResult


class Bucket:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        if per_minute < 1:
            raise ValueError("per_minute must be at least 1")
        self.capacity, self.rate = float(per_minute), per_minute / 60.0
        self._tokens, self._clock, self._sleep = float(per_minute), clock, sleep
        self._at = clock()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = self._clock()
        self._tokens = min(self.capacity, self._tokens + (now - self._at) * self.rate)
        self._at = now

    def acquire(self, max_wait: float) -> bool:
        deadline = self._clock() + max_wait
        while True:
            with self._lock:
                self._refill()
                if self._tokens >= 1:
                    self._tokens -= 1
                    return True
                wait = (1 - self._tokens) / self.rate
            if self._clock() + wait > deadline:
                return False
            self._sleep(wait)


class RateLimited:
    """wrap a port so every call spends a token from its tenant's bucket."""

    def __init__(self, port_for: Callable[[int], TmsPort], per_minute: int, max_wait: float = 5.0,
                 clock=time.monotonic, sleep=time.sleep):
        self._port_for, self._per_minute, self._max_wait = port_for, per_minute, max_wait
        self._clock, self._sleep = clock, sleep
        self._buckets: dict[int, Bucket] = {}
        self._lock = threading.Lock()

    def __call__(self, tenant_id: int) -> TmsPort:
        with self._lock:
            bucket = self._buckets.setdefault(tenant_id, Bucket(self._per_minute, self._clock, self._sleep))
        return _Limited(self._port_for(tenant_id), bucket, self._max_wait)


class _Limited:
    def __init__(self, port: TmsPort, bucket: Bucket, max_wait: float):
        self._port, self._bucket, self._max_wait = port, bucket, max_wait

    def write(self, request: IntentRequest) -> WriteResult:
        if not self._bucket.acquire(self._max_wait):
            return WriteResult(WriteOutcome.UNKNOWN, 429, "rate_limited_local")   # nothing was sent
        return self._port.write(request)

    def read_back(self, request: IntentRequest) -> ReadResult:
        if not self._bucket.acquire(self._max_wait):
            return ReadResult(Verdict.INCONCLUSIVE, "rate_limited_local")
        return self._port.read_back(request)

    def get_ndr_case(self, awb: str) -> NdrCase | None:
        if not self._bucket.acquire(self._max_wait):
            raise TmsUnavailable("rate_limited_local")
        return self._port.get_ndr_case(awb)

    def check_pincode(self, pincode: str) -> bool | None:
        if not self._bucket.acquire(self._max_wait):
            return None
        return self._port.check_pincode(pincode)

    def __getattr__(self, name):
        return getattr(self._port, name)
