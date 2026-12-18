import json
import os
import re
import sys
import unicodedata

# ---------- настройки ----------
# Первая база
DATA1_DIR = sys.argv[1] if len(sys.argv) > 1 else "data"
# Вторая база (локальная папка data2, созданная build_second_db.py)
DATA2_DIR = sys.argv[2] if len(sys.argv) > 2 else "data2"

MAX_LIMIT = 100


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


# ---------- первая база ----------

class DB1:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.index_dir = os.path.join(data_dir, "index")
        self.tokens_dir = os.path.join(data_dir, "tokens")
        self.channels_dir = os.path.join(data_dir, "channels")
        self._index_cache = {}
        self._token_cache = {}
        self._channel_cache = {}

    def _load(self, path):
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        return None

    def _index_shard(self, key):
        if key not in self._index_cache:
            self._index_cache[key] = self._load(os.path.join(self.index_dir, f"{key}.json")) or []
        return self._index_cache[key]

    def _token_shard(self, key):
        if key not in self._token_cache:
            self._token_cache[key] = self._load(os.path.join(self.tokens_dir, f"{key}.json")) or {}
        return self._token_cache[key]

    def _channel(self, cid):
        if cid not in self._channel_cache:
            data = self._load(os.path.join(self.channels_dir, f"{cid}.json")) or []
            self._channel_cache[cid] = {t.get("uidTrack"): t for t in data if isinstance(t, dict)}
        return self._channel_cache[cid]

    def _by_tokens(self, query):
        tokens = tokenize(query)
        if not tokens:
            return []
        per, by_id = [], {}
        for tok in tokens:
            shard = self._token_shard(tok[0] if tok[0].isalnum() and tok[0].isascii() else "_other")
            matches = set()
            for key, recs in shard.items():
                if tok in key:
                    for rec in recs:
                        rid = rec.get("id")
                        if rid is None:
                            continue
                        matches.add(rid)
                        by_id[rid] = rec
            per.append(matches)
        if not per:
            return []
        common = set.intersection(*per) if len(per) > 1 else per[0]
        return [by_id[i] for i in common if i in by_id]

    def _by_index(self, query):
        norm = normalize(query)
        if not norm:
            return []
        keys = {norm[0] if norm and "a" <= norm[0] <= "z" else "_other", "_other"}
        out = []
        for k in keys:
            for rec in self._index_shard(k):
                if norm in normalize(rec.get("e", "")) or norm in normalize(rec.get("t", "")):
                    out.append(rec)
        return out

    def search(self, query, limit=MAX_LIMIT):
        seen = {}
        for rec in self._by_tokens(query) + self._by_index(query):
            rid = rec.get("id")
            if rid is not None and rid not in seen:
                seen[rid] = rec
        norm = normalize(query)
        results = sorted(
            seen.values(),
            key=lambda r: (
                0 if normalize(r.get("e", "")).startswith(norm) or normalize(r.get("t", "")).startswith(norm) else 1,
                normalize(r.get("e", "")),
                normalize(r.get("t", "")),
            ),
        )[:limit]
        out = []
        for rec in results:
            full = self._channel(str(rec.get("c"))).get(rec.get("id"), {})
            out.append({
                "id": rec.get("id"),
                "titleExecutorFull": rec.get("e", ""),
                "titleTrack": rec.get("t", ""),
                "coverOriginal": full.get("coverOriginal", ""),
                "audiofile": full.get("audiofile", ""),
                "duration": rec.get("d", full.get("duration", 0)),
            })
        return out


# ---------- вторая база ----------

class DB2(DB1):
    def __init__(self, data_dir):
        super().__init__(data_dir)
        self.artists_dir = os.path.join(data_dir, "artists")

    def _artist_shard(self, key):
        if key not in self._channel_cache:
            data = self._load(os.path.join(self.artists_dir, f"{key}.json")) or []
            self._channel_cache[key] = {r.get("id"): r for r in data if isinstance(r, dict)}
        return self._channel_cache[key]

    def search(self, query, limit=MAX_LIMIT):
        seen = {}
        for rec in self._by_tokens(query) + self._by_index(query):
            rid = rec.get("id")
            if rid is not None and rid not in seen:
                seen[rid] = rec
        norm = normalize(query)
        results = sorted(
            seen.values(),
            key=lambda r: (
                0 if normalize(r.get("e", "")).startswith(norm) or normalize(r.get("t", "")).startswith(norm) else 1,
                normalize(r.get("e", "")),
                normalize(r.get("t", "")),
            ),
        )[:limit]
        out = []
        for rec in results:
            full = self._artist_shard(rec.get("c")).get(rec.get("id"), {})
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


# ---------- вывод ----------

def print_results(title, results):
    print(f"\n=== {title} — найдено: {len(results)} ===")
    for r in results:
        mm, ss = divmod(int(r.get("duration") or 0), 60)
        print(f"  [{r['id']}] {r['titleExecutorFull']} — {r['titleTrack']}  ({mm}:{ss:02d})")
        if r.get("coverOriginal"):
            print(f"       cover: {r['coverOriginal']}")
        if r.get("audiofile"):
            print(f"       mp3:   {r['audiofile']}")
        if r.get("genre"):
            print(f"       genre: {r['genre']}")


def main():
    db1 = DB1(DATA1_DIR)
    db2 = DB2(DATA2_DIR)

    print(f"DB1: {os.path.abspath(DATA1_DIR)}")
    print(f"DB2: {os.path.abspath(DATA2_DIR)}")
    print("Введите запрос (пусто — выход).\n")

    while True:
        try:
            query = input("search> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not query:
            break

        # Ищем в обеих базах независимо, с максимальным лимитом
        results1 = db1.search(query, limit=MAX_LIMIT)
        results2 = db2.search(query, limit=MAX_LIMIT)

        print_results("DB1 (101.ru)", results1)
        print_results("DB2 (hitmos)", results2)
        print()


if __name__ == "__main__":
    main()