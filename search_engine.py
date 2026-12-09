import json
import os
import re
import unicodedata
from threading import Lock

import requests

# ---------- конфигурация ----------
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
INDEX_DIR = os.path.join(DATA_DIR, "index")
TOKENS_DIR = os.path.join(DATA_DIR, "tokens")

# Базовый URL blob-storage, куда вынесены channels/*.json
# Пример: https://7ohzxlmljkoepu1k.public.blob.vercel-storage.com
CHANNELS_BASE_URL = os.environ.get(
    "CHANNELS_BASE_URL",
    "https://7ohzxlmljkoepu1k.public.blob.vercel-storage.com"
).rstrip("/")

# Таймаут HTTP-запроса к blob storage (сек)
CHANNELS_HTTP_TIMEOUT = float(os.environ.get("CHANNELS_HTTP_TIMEOUT", "10"))


# ---------- утилиты ----------

def normalize(text: str) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower()


TOKEN_RE = re.compile(r"[\w]+", re.UNICODE)


def tokenize(text: str):
    return [tok for tok in TOKEN_RE.findall(normalize(text)) if len(tok) >= 2]


def shard_key(text: str) -> str:
    n = normalize(text)
    if not n:
        return "_other"
    ch = n[0]
    return ch if "a" <= ch <= "z" else "_other"


def token_shard_key(token: str) -> str:
    if not token:
        return "_other"
    ch = token[0]
    if "0" <= ch <= "9" or "a" <= ch <= "z":
        return ch
    return "_other"


# ---------- кэш ----------

_lock = Lock()
_index_cache: dict[str, list] = {}
_token_cache: dict[str, dict] = {}
_channel_cache: dict[str, dict] = {}
_channel_failed: set[str] = set()   # чтобы не долбить blob повторно при 404/ошибке


def _load_index_shard(key: str):
    with _lock:
        if key in _index_cache:
            return _index_cache[key]
    path = os.path.join(INDEX_DIR, f"{key}.json")
    data = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    with _lock:
        _index_cache[key] = data
    return data


def _load_token_shard(key: str):
    with _lock:
        if key in _token_cache:
            return _token_cache[key]
    path = os.path.join(TOKENS_DIR, f"{key}.json")
    data = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    with _lock:
        _token_cache[key] = data
    return data


def _load_channel(channel_id: str) -> dict:
    """
    Загружает {channelId}.json из Vercel Blob, индексирует по uidTrack.
    Кэш в памяти процесса — повторные запросы к тому же каналу не ходят в сеть.
    """
    with _lock:
        if channel_id in _channel_cache:
            return _channel_cache[channel_id]
        if channel_id in _channel_failed:
            return {}

    url = f"{CHANNELS_BASE_URL}/channels/{channel_id}.json"
    by_id: dict = {}
    try:
        resp = requests.get(url, timeout=CHANNELS_HTTP_TIMEOUT)
        if resp.status_code == 200:
            tracks = resp.json()
            if isinstance(tracks, list):
                by_id = {t.get("uidTrack"): t for t in tracks if isinstance(t, dict)}
        else:
            # 404 и прочее — запоминаем, чтобы не пытаться снова
            with _lock:
                _channel_failed.add(channel_id)
            print(f"[channels] {channel_id}: HTTP {resp.status_code} ({url})")
    except (requests.RequestException, ValueError) as e:
        with _lock:
            _channel_failed.add(channel_id)
        print(f"[channels] {channel_id}: ошибка загрузки {url}: {e}")

    with _lock:
        _channel_cache[channel_id] = by_id
    return by_id


def _get_full_track(record: dict) -> dict:
    channel_id = record.get("c")
    uid = record.get("id")
    if channel_id is None or uid is None:
        return {}
    return _load_channel(str(channel_id)).get(uid, {})


# ---------- стратегии ----------

def _search_by_index(query: str):
    norm = normalize(query)
    if not norm:
        return []
    keys = {shard_key(norm), "_other"}
    results = []
    for k in keys:
        for rec in _load_index_shard(k):
            if norm in normalize(rec.get("e", "")) or norm in normalize(rec.get("t", "")):
                results.append(rec)
    return results


def _search_by_tokens(query: str):
    tokens = tokenize(query)
    if not tokens:
        return []
    per_token_ids = []
    id_to_record = {}
    for tok in tokens:
        shard = _load_token_shard(token_shard_key(tok))
        matches = set()
        for key, records in shard.items():
            if tok in key:
                for rec in records:
                    rid = rec.get("id")
                    if rid is None:
                        continue
                    matches.add(rid)
                    id_to_record[rid] = rec
        per_token_ids.append(matches)
    if not per_token_ids:
        return []
    common = set.intersection(*per_token_ids) if len(per_token_ids) > 1 else per_token_ids[0]
    return [id_to_record[i] for i in common if i in id_to_record]


# ---------- публичный API ----------

def search(query: str, limit: int = 20) -> list[dict]:
    token_results = _search_by_tokens(query)
    index_results = _search_by_index(query)

    seen = {}
    for rec in token_results + index_results:
        rid = rec.get("id")
        if rid is None or rid in seen:
            continue
        seen[rid] = rec

    norm = normalize(query)
    def sort_key(rec):
        e = normalize(rec.get("e", ""))
        t = normalize(rec.get("t", ""))
        return (0 if e.startswith(norm) or t.startswith(norm) else 1, e, t)

    results = sorted(seen.values(), key=sort_key)[:limit]

    out = []
    for rec in results:
        full = _get_full_track(rec)
        out.append({
            "id": rec.get("id"),
            "titleExecutorFull": rec.get("e", ""),
            "titleTrack": rec.get("t", ""),
            "coverOriginal": full.get("coverOriginal", ""),
            "audiofile": full.get("audiofile", ""),
            "duration": rec.get("d", full.get("duration", 0)),
        })
    return out


def stats() -> dict:
    manifest_path = os.path.join(DATA_DIR, "index.json")
    if not os.path.exists(manifest_path):
        return {"totalTracks": 0, "shards": 0, "tokenShards": 0}
    with open(manifest_path, "r", encoding="utf-8") as f:
        m = json.load(f)
    return {
        "totalTracks": m.get("totalTracks", 0),
        "shards": len(m.get("shards", [])),
        "tokenShards": len(m.get("tokenShards", [])),
    }