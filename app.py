from flask import Flask, request, jsonify
from flask_cors import CORS

import search_engine

app = Flask(__name__)
CORS(app, origins="*")


@app.get("/api/search")
def api_search():
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"error": "Параметр 'q' обязателен"}), 400

    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        return jsonify({"error": "Параметр 'limit' должен быть числом"}), 400
    limit = max(1, min(limit, 100))

    results = search_engine.search(q, limit=limit)
    return jsonify(results)


@app.get("/api/stats")
def api_stats():
    return jsonify(search_engine.stats())


@app.get("/api/health")
def api_health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
