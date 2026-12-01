"""Shared HTTP client with retries, timeouts, and polite throttling."""

from __future__ import annotations

import threading
import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}


class HttpClient:
    def __init__(self, timeout_sec: float = 15.0, min_interval_sec: float = 0.25) -> None:
        self.timeout_sec = timeout_sec
        self.min_interval_sec = min_interval_sec
        self._last_request_ts = 0.0
        self._lock = threading.Lock()
        self._local = threading.local()

    @property
    def session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update(DEFAULT_HEADERS)
            retries = Retry(
                total=1,
                connect=1,
                read=0,
                status=1,
                backoff_factor=0.4,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=("GET", "POST"),
            )
            adapter = HTTPAdapter(max_retries=retries)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            self._local.session = sess
        return sess

    def _throttle(self) -> None:
        with self._lock:
            elapsed = time.monotonic() - self._last_request_ts
            if elapsed < self.min_interval_sec:
                time.sleep(self.min_interval_sec - elapsed)
            self._last_request_ts = time.monotonic()

    def _req_timeout(self, timeout: float | None) -> tuple[float, float]:
        read_t = float(timeout or self.timeout_sec)
        return (min(5.0, read_t), read_t)

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        self._throttle()
        resp = self.session.get(
            url,
            params=params,
            headers=headers,
            timeout=self._req_timeout(timeout),
        )
        resp.raise_for_status()
        return resp.json()

    def get_text(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> str:
        self._throttle()
        resp = self.session.get(
            url,
            params=params,
            headers=headers,
            timeout=self._req_timeout(timeout),
        )
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text

    def post_json(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        resp = self.session.post(
            url,
            json=payload,
            headers=headers,
            timeout=timeout or self.timeout_sec,
        )
        resp.raise_for_status()
        return resp.json()
