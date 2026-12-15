"""Stdlib HTTP client shaped like the slice of `requests` that core/gemini.py uses.

The FreeHand runtime installs no third-party packages into its interpreter, so senses carries its own transport
instead of depending on `requests`.
"""
from __future__ import annotations

import json as _json
import socket
import urllib.error
import urllib.parse
import urllib.request


class RequestException(Exception):
    pass


class Timeout(RequestException):
    pass


class _Headers(dict):
    def __init__(self, items: Any) -> None:
        super().__init__((str(k), v) for k, v in (items or []))
        self._lower = {str(k).lower(): v for k, v in (items or [])}

    def get(self, key: str, default: Any = None) -> Any:
        return self._lower.get(str(key).lower(), default)

    def __getitem__(self, key: str) -> Any:
        return self._lower[str(key).lower()] if str(key).lower() in self._lower else super().__getitem__(key)

    def __contains__(self, key: object) -> bool:
        return str(key).lower() in self._lower or super().__contains__(key)


class Response:
    def __init__(self, status: int, headers: Any, body: bytes) -> None:
        self.status_code = status
        self.headers = _Headers(headers)
        self.content = body

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")

    def json(self) -> Any:
        return _json.loads(self.content.decode("utf-8"))


def _request(method: str, url: str, headers: dict[str, str] | None = None, json_body: Any = None,
             data: Any = None, timeout: Any = None, params: dict[str, Any] | None = None) -> Response:
    if params:
        query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        url = url + ("&" if "?" in url else "?") + query
    hdrs = dict(headers or {})
    body: bytes | None = None
    if json_body is not None:
        body = _json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif data is not None:
        body = data.read() if hasattr(data, "read") else (data if isinstance(data, bytes) else str(data).encode("utf-8"))
    request = urllib.request.Request(url, data=body, headers=hdrs, method=method.upper())
    read_s = timeout[1] if isinstance(timeout, tuple) else (timeout or 60)
    try:
        with urllib.request.urlopen(request, timeout=float(read_s)) as resp:
            return Response(resp.status, resp.headers.items(), resp.read())
    except urllib.error.HTTPError as exc:
        return Response(exc.code, exc.headers.items() if exc.headers else [], exc.read() or b"")
    except (socket.timeout, TimeoutError) as exc:
        raise Timeout(str(exc)) from None
    except urllib.error.URLError as exc:
        if isinstance(getattr(exc, "reason", None), (socket.timeout, TimeoutError)):
            raise Timeout(str(exc)) from None
        raise RequestException(str(exc)) from None
    except OSError as exc:
        raise RequestException(str(exc)) from None


class Session:
    def post(self, url: str, headers: dict[str, str] | None = None, json: Any = None, data: Any = None,
             timeout: Any = None) -> Response:
        return _request("POST", url, headers=headers, json_body=json, data=data, timeout=timeout)

    def get(self, url: str, headers: dict[str, str] | None = None, timeout: Any = None) -> Response:
        return _request("GET", url, headers=headers, timeout=timeout)

    def delete(self, url: str, headers: dict[str, str] | None = None, timeout: Any = None) -> Response:
        return _request("DELETE", url, headers=headers, timeout=timeout)


def get(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
        timeout: Any = None) -> Response:
    return _request("GET", url, headers=headers, timeout=timeout, params=params)


def post(url: str, json: Any = None, data: Any = None, params: dict[str, Any] | None = None,
         headers: dict[str, str] | None = None, timeout: Any = None) -> Response:
    return _request("POST", url, headers=headers, json_body=json, data=data, timeout=timeout, params=params)


def put(url: str, data: Any = None, params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None, timeout: Any = None) -> Response:
    return _request("PUT", url, headers=headers, data=data, timeout=timeout, params=params)


def delete(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
           timeout: Any = None) -> Response:
    return _request("DELETE", url, headers=headers, timeout=timeout, params=params)
