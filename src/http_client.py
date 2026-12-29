"""Zero-dependency HTTP client with retries, Korean encoding fallback, and legacy SSL support."""
from __future__ import annotations

import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Dict, Optional

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _make_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    except ssl.SSLError:
        pass
    return ctx


SSL_CTX = _make_ssl_context()
STRICT_SSL_CTX = ssl.create_default_context()
_STRICT_SSL_HOSTS = frozenset({"api.telegram.org", "api.github.com"})


class _Redirect308Handler(urllib.request.HTTPRedirectHandler):
    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302


_OPENER = urllib.request.build_opener(_Redirect308Handler, urllib.request.HTTPSHandler(context=SSL_CTX))
_STRICT_OPENER = urllib.request.build_opener(_Redirect308Handler, urllib.request.HTTPSHandler(context=STRICT_SSL_CTX))


@dataclass
class HttpResponse:
    status: int
    url: str
    text: str
    headers: Dict[str, str]


def _decode_bytes(raw: bytes, content_type: str) -> str:
    ct_lower = content_type.lower()
    if "euc-kr" in ct_lower or "ks_c_5601" in ct_lower or "ms949" in ct_lower or "cp949" in ct_lower:
        order = ("cp949", "euc-kr", "utf-8")
    else:
        order = ("utf-8", "cp949", "euc-kr")
    for enc in order:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def fetch(
    url: str,
    *,
    method: str = "GET",
    form_data: Optional[Dict[str, object]] = None,
    json_bytes: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 15,
    retries: int = 2,
) -> HttpResponse:
    req_headers = dict(DEFAULT_HEADERS)
    if headers:
        req_headers.update(headers)

    payload: Optional[bytes] = None
    if form_data is not None:
        payload = urllib.parse.urlencode(form_data).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
    elif json_bytes is not None:
        payload = json_bytes
        req_headers.setdefault("Content-Type", "application/json; charset=UTF-8")

    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=payload, headers=req_headers, method=method)
            host = urllib.parse.urlsplit(url).hostname or ""
            opener = _STRICT_OPENER if host in _STRICT_SSL_HOSTS else _OPENER
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                ct = resp.headers.get("Content-Type", "")
                text = _decode_bytes(raw, ct)
                hdr_dict = {k.lower(): v for k, v in resp.headers.items()}
                return HttpResponse(status=resp.status, url=resp.geturl(), text=text, headers=hdr_dict)
        except urllib.error.HTTPError as e:
            last_err = e
            if 400 <= e.code < 500 and e.code != 429:
                raise
        except Exception as e:
            last_err = e
        if attempt < retries:
            time.sleep(0.8 * (attempt + 1))

    assert last_err is not None
    raise last_err
