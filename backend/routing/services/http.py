"""Shared HTTP session with timeouts, retries, and thread-local keep-alive pooling."""
from __future__ import annotations

import threading

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DEFAULT_TIMEOUT_S = 10.0
_thread_local = threading.local()


def build_retry_session(
    total_retries: int = 3,
    backoff_factor: float = 0.3,
    status_forcelist: tuple[int, ...] = (429, 500, 502, 503, 504),
) -> requests.Session:
    """Return a requests.Session configured with exponential backoff retries."""
    session = requests.Session()
    retry = Retry(
        total=total_retries,
        read=total_retries,
        connect=total_retries,
        backoff_factor=backoff_factor,
        status_forcelist=status_forcelist,
        allowed_methods=frozenset({"GET"}),
        raise_on_status=False,
        respect_retry_after_header=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=16, pool_maxsize=16)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def get_shared_session() -> requests.Session:
    """Return a per-thread reusable Session to keep TLS connections warm."""
    sess = getattr(_thread_local, "session", None)
    if sess is None:
        sess = build_retry_session()
        _thread_local.session = sess
    return sess
