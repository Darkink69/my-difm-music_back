import json
import os
import re
import unicodedata

from blob_utils import load_json_from_blob

# Базовый URL второй базы на Hugging Face (resolve-ссылки!)
BASE_URL = os.environ.get(
    "SECOND_DB_BASE_URL",
    "https://huggingface.co/datasets/2chch/data2/resolve/main"
).rstrip("/")

# Локальная папка (для локального теста); если задана — читаем с диска
LOCAL_DIR = os.environ.get("SECOND_DB_LOCAL_DIR", "").rstrip("/")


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


def index_shard_key(name: str) -> str:
    n = normalize(name)
    if n and "a" <= n[0] <= "z":
        return n[0]
    return "_other"


def token_shard_key(token: str) -> str:
    if not token:
        return "_other"
    ch = token[0]
    if ("0" <= ch <= "9") or ("a" <= ch <= "z"):
        return ch
    return "_other"


# ---------- загрузка шардов ----------

def _load(rel_path: str):
    """
    rel_path — например 'index/f.json', 'tokens/7.json', 'artists/01.json', 'index.json'.
    Локально читаем из LOCAL_DIR, иначе — через HTTP из HF (resolve-ссылка).
    """
    if LOCAL_DIR:
        local_path = os.path.join(LOCAL_DIR, rel_path)
        if os.path.exists(local_path):
            with open(local_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return None
    url = f"{BASE_URL}/{rel_path}"
    return load_json_from_blob(url)


def _load_index_shard(key: str):
    return _load(f"index/{key}.json") or []


def _load_token_shard(key: str):
    return _load(f"tokens/{key}.json") or {}


def _load_artist_shard(key: str) -> dict:
    data = _load(f"artists/{key}.json") or []
    return {r.get("id"): r for r in data if isinstance(r, dict)}


# ---------- поиск ----------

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


def _search_by_index(query: str):
    norm = normalize(query)
    if not norm:
        return []
    keys = {index_shard_key(norm), "_other"}
    results = []
    for k in keys:
        for rec in _load_index_shard(k):
            if norm in normalize(rec.get("e", "")) or norm in normalize(rec.get("t", "")):
                results.append(rec)
    return results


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

    artist_cache: dict[str, dict] = {}
    out = []
    for rec in results:
        shard_key = rec.get("c")
        if shard_key not in artist_cache:
            artist_cache[shard_key] = _load_artist_shard(shard_key)
        full = artist_cache[shard_key].get(rec.get("id"), {})
        out.append({
            "id": rec.get("id"),
            "titleExecutorFull": rec.get("e", ""),
            "titleTrack": rec.get("t", ""),
            "coverOriginal": full.get("coverOriginal", ""),
            "audiofile": full.get("audiofile", ""),
            "duration": rec.get("d", full.get("duration", 0)),
            "genre": full.get("genre", rec.get("g", "")),
        })
    return out


def stats() -> dict:
    m = _load("index.json") or {}
    return {
        "totalTracks": m.get("totalTracks", 0),
        "shards": len(m.get("shards", [])),
        "tokenShards": len(m.get("tokenShards", [])),
        "artists": len(m.get("artists", [])),
    }