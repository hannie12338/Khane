"""화면이 자바스크립트로 그려지는 채용사이트의 상세 원문 읽기.

주소만 받아서는 빈 화면이 와서, 사이트가 화면을 그릴 때 쓰는 요청을 그대로 보낸다.
본문이 그림 한 장인 곳이 많아 결과 HTML 의 <img> 는 호출한 쪽이 문자인식으로 읽는다.
"""
from __future__ import annotations

import datetime as dt
import html
import http.cookiejar
import json
import re
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional

from src.http_client import DEFAULT_HEADERS, SSL_CTX

UUH = "https://recruit.uuh.ulsan.kr:8443/uuhrecruit/"
SCHMC = "https://jobapplication.schmc.ac.kr"
CHAMC = "https://recruit.chamc.co.kr"
SEOUL_BOARDS = {"ephosp": 12633, "childhosp": 11870, "sbhosp": 7005}
SEOUL = re.compile(r"^https://(ephosp|childhosp|sbhosp)\.seoul\.go\.kr/[^#]*#view/(\d+)$")  # 은평·어린이·서북병원 공용 게시판

Send = Callable[..., str]


def _session() -> Send:
    """쿠키를 이어 쓰는 요청 함수. send(url, data=None, headers=None) -> 글."""
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        urllib.request.HTTPSHandler(context=SSL_CTX),
    )

    def send(url: str, data: Optional[bytes] = None, headers: Optional[Dict[str, str]] = None) -> str:
        req = urllib.request.Request(url, data=data, headers={**DEFAULT_HEADERS, **(headers or {})})
        with opener.open(req, timeout=10) as resp:
            return resp.read(12_000_000).decode("utf-8", "replace")

    return send


def _json_post(send: Send, url: str, body: Dict[str, Any]) -> Any:
    return json.loads(send(url, json.dumps(body).encode("utf-8"), {
        "Content-Type": "application/json; charset=UTF-8", "X-Requested-With": "XMLHttpRequest",
    }))


def schmc_html(url: str, send: Send) -> str:
    m = re.search(r"project=(\d+)", url)
    if not m:
        return ""
    project = int(m.group(1))
    rows = _json_post(send, f"{SCHMC}/recruit/biz/job/getJobAllListFromFrontNew", {
        "searchword": "", "currentpage": 1, "recordnumberperpage": 60, "totalcount": 0,
        "departmentidx": 0, "careeridx": 0,
    })
    row = _find_dict(rows, lambda d: str(d.get("projectidx")) == str(project) and d.get("jobidx"))
    if not row:
        return ""
    detail = _json_post(send, f"{SCHMC}/recruit/biz/job/getProjectJob",
                        {"projectidx": project, "jobidx": row["jobidx"]})
    found = _find_dict(detail, lambda d: d.get("contents"))
    return str(found["contents"]) if found else ""


def chamc_html(url: str, send: Send) -> str:
    m = re.search(r"/announcement/(RG[\w-]+)", url)
    if not m:
        return ""
    data = _json_post(send, f"{CHAMC}/recruit/announcement/recruitAnnouncementDetail.ckd", {"recrId": m.group(1)})
    return str((data.get("recruitAnnouncementDetail") or {}).get("recrDesc") or "")


def _find_dict(node: Any, ok: Callable[[Dict[str, Any]], Any]) -> Optional[Dict[str, Any]]:
    if isinstance(node, dict):
        if ok(node):
            return node
        node = list(node.values())
    if isinstance(node, list):
        for sub in node:
            hit = _find_dict(sub, ok)
            if hit:
                return hit
    return None


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def uuh_html(title: str, send: Send) -> str:
    """울산대병원은 공고별 주소가 없다. 첫 화면에서 같은 제목의 단추를 눌러 본문을 받는다."""
    ts = str(int(dt.datetime.now().timestamp() * 1000))
    form = {
        "v-browserDetails": "1", "theme": "dashboard", "v-appId": "uuhrecruit-589680522",
        "v-sh": "1080", "v-sw": "1920", "v-cw": "1440", "v-ch": "900", "v-curdate": ts,
        "v-tzo": "-540", "v-dstd": "0", "v-rtzo": "-540", "v-dston": "false",
        "v-vw": "1440", "v-vh": "900", "v-loc": UUH, "v-wn": "uuhrecruit",
    }
    boot = json.loads(send(f"{UUH}?v-{ts}", urllib.parse.urlencode(form).encode("utf-8"),
                           {"Content-Type": "application/x-www-form-urlencoded", "Referer": UUH}))
    uidl = json.loads(boot.get("uidl") or "{}")
    want = _norm(title)
    if not want:
        return ""
    captions = {k: _norm(str((v or {}).get("caption") or "")) for k, v in (uidl.get("state") or {}).items()}
    hits = [k for k, c in captions.items() if c == want]
    if len(hits) != 1:  # 같은 제목이 둘이면 어느 공고인지 모른다
        return ""
    click = {
        "altKey": False, "button": "LEFT", "clientX": 1, "clientY": 1, "ctrlKey": False,
        "metaKey": False, "relativeX": 1, "relativeY": 1, "shiftKey": False, "type": 1,
    }
    body = {
        "csrfToken": uidl.get("Vaadin-Security-Key"),
        "rpc": [[hits[0], "com.vaadin.shared.ui.button.ButtonServerRpc", "click", [click]]],
        "syncId": uidl.get("syncId", 0), "clientId": 0,
    }
    text = send(f"{UUH}UIDL/?v-uiId={boot.get('v-uiId', 0)}", json.dumps(body).encode("utf-8"),
                {"Content-Type": "application/json; charset=UTF-8", "Referer": UUH})
    answer = json.loads(text.replace("for(;;);", "", 1))[0]
    parts = [str((v or {}).get("text") or "") for v in (answer.get("state") or {}).values()]
    return " ".join(p for p in parts if re.search(r"<(img|p|div|table)\b", p, re.I))


def seoul_html(url: str, send: Send) -> str:
    """서울시 공용 게시판 글: 본문(대개 그림)과 첨부파일 이름."""
    m = SEOUL.match(url)
    post = (json.loads(send(f"https://seoulboard.seoul.go.kr/front/{m.group(2)}/bbs.json?bbsNo={SEOUL_BOARDS[m.group(1)]}")).get("bbsTypeVO") or {}) if m else {}
    names = " ".join(str(f.get("orginlFileNm") or "") for f in post.get("bbsFileList") or [] if isinstance(f, dict))
    return f"{post.get('cn') or ''} <p>{html.escape(names)}</p>" if post else ""


def has_reader(url: str) -> bool:
    return (url.startswith(SCHMC) and "project=" in url) or (url.startswith(CHAMC) and "/announcement/RG" in url) \
        or url.startswith(UUH) or bool(SEOUL.match(url))


def detail_html(url: str, title: str = "", send: Optional[Send] = None) -> str:
    """has_reader 인 공고의 본문 HTML. 못 찾으면 빈 문자열, 접속 실패는 예외."""
    send = send or _session()
    if url.startswith(SCHMC):
        return schmc_html(url, send)
    if url.startswith(CHAMC):
        return chamc_html(url, send)
    if url.startswith(UUH):
        return uuh_html(title, send)
    if SEOUL.match(url):
        return seoul_html(url, send)
    return ""
