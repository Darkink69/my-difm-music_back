import json
import os
import threading
import requests

_lock = threading.Lock()
_cache: dict[str, object] = {}
_failed: set[str] = set()

TIMEOUT = float(os.environ.get("BLOB_HTTP_TIMEOUT", "20"))

_HF_TOKEN = os.environ.get("HF_TOKEN", "")


def _headers_for(url: str) -> dict:
    headers = {"Accept": "application/json"}
    if _HF_TOKEN and "huggingface.co" in url:
        headers["Authorization"] = f"Bearer {_HF_TOKEN}"
    return headers


def load_json_from_blob(url: str, cache_key: str | None = None):
    key = cache_key or url
    with _lock:
        if key in _cache:
            return _cache[key]
        if key in _failed:
            return None

    try:
        r = requests.get(
            url,
            timeout=TIMEOUT,
            headers=_headers_for(url),
            allow_redirects=True,  # ← исправлено
        )
        if r.status_code == 200:
            ct = r.headers.get("content-type", "")
            if "json" in ct or r.text.lstrip().startswith(("{", "[")):
                data = r.json()
                with _lock:
                    _cache[key] = data
                return data
            print(f"[blob] {key}: ответ не JSON (content-type={ct})")
        else:
            print(f"[blob] {key}: HTTP {r.status_code}")
    except (requests.RequestException, ValueError) as e:
        print(f"[blob] {key}: {e}")

    with _lock:
        _failed.add(key)
    return None