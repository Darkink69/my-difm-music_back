import os
from flask import Flask, request, jsonify
from flask_cors import CORS

import search_engine       # первая база
import search_engine2      # вторая база

app = Flask(__name__)
# CORS(app, origins=os.environ.get("CORS_ORIGINS", "*"))
CORS(
    app,
    resources={r"/*": {"origins": "*"}},
    allow_headers="*",
    methods=["GET", "POST", "OPTIONS"],
    supports_credentials=False,
)


def _parse_params():
    q = (request.args.get("q") or "").strip()
    if not q:
        return None, None, (jsonify({"error": "Параметр 'q' обязателен"}), 400)
    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        return None, None, (jsonify({"error": "Параметр 'limit' должен быть числом"}), 400)
    limit = max(1, min(limit, 100))
    return q, limit, None


@app.get("/api/search")
def api_search():
    """Поиск по первой базе (101.ru-подобной)."""
    q, limit, err = _parse_params()
    if err:
        return err
    return jsonify(search_engine.search(q, limit=limit))


@app.get("/api/search2")
def api_search2():
    """Поиск по второй базе (hitmos-подобной)."""
    q, limit, err = _parse_params()
    if err:
        return err
    return jsonify(search_engine2.search(q, limit=limit))


@app.get("/api/stats")
def api_stats():
    return jsonify({"db1": search_engine.stats(), "db2": search_engine2.stats()})


@app.get("/api/health")
def api_health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)