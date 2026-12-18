#!/usr/bin/env python3
"""Phòng thử thuật toán chọn số.

1. Kiểm thử quá khứ (walk-forward): mỗi thuật toán chỉ dùng các kỳ trước để chọn bộ số cho kỳ sau,
   chấm trên nửa sau lịch sử, so với chọn ngẫu nhiên.
2. Theo dõi tiếp từ 19/12/2026: cùng các thuật toán đó chấm trên các kỳ quay sau ngày đăng ký,
   để không thể "chọn thuật toán sau khi đã biết kết quả". Quy tắc đăng ký trước: chỉ dùng một thuật toán
   cho bộ số khi nó vượt ngẫu nhiên với z ≥ 3 trên ít nhất 100 kỳ theo dõi tiếp.
"""
import json, math, warnings
from math import comb
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier

warnings.filterwarnings("ignore")
DATA = Path(__file__).resolve().parent.parent / "data"
FORWARD_SINCE = "2026-12-19"
ADOPT_Z, ADOPT_N = 3.0, 100


def load(game):
    rows, dates = {}, {}
    if game == "lotto":
        hist = DATA / "lotto_history.json"
        src = list(json.loads(hist.read_text()).values()) if hist.exists() else []
        src += json.loads((DATA / "lotto.json").read_text())["rows"]
        for r in src:
            rows[r["id"]], dates[r["id"]] = r["numbers"][:5], r["date"]
        return 35, 5, rows, dates
    for line in (DATA / "raw" / ("power645.jsonl" if game == "mega" else "power655.jsonl")).read_text().splitlines():
        r = json.loads(line)
        rows[int(r["id"])], dates[int(r["id"])] = r["result"][:6], r["date"]
    for r in json.loads((DATA / "jackpots.json").read_text())[game]:
        rows[r["id"]], dates[r["id"]] = r["numbers"][:6], r["date"]
    return (45 if game == "mega" else 55), 6, rows, dates


def feats(M, t, pool):
    past = M[:t]
    f = [past[-w:].mean(0) for w in (5, 10, 30, 100)] + [past.mean(0)]
    seen = np.where(past.any(0), t - 1 - (len(past) - 1 - np.argmax(past[::-1], 0)), t)
    f += [seen / 50, past[-1], past[-2], (past[-200:].T @ past[-200:]) @ past[-1] / 200]
    return np.stack(f, 1)


NAMES = ["Số nóng (10 kỳ)", "Số nóng (30 kỳ)", "Số nóng (100 kỳ)", "Số nóng (toàn bộ)", "Số lạnh (100 kỳ)",
         "Số lâu chưa ra (gan)", "Lặp số kỳ trước", "Hay đi cùng số kỳ trước", "Chuỗi Markov",
         "Học máy: hồi quy logistic", "Học máy: gradient boosting",
         "Số nóng trong khối 100 kỳ hiện tại", "Số ra nhiều theo cùng thứ, cùng khung giờ", "Chọn ngẫu nhiên"]


def run(game):
    pool, k, rows, dates = load(game)
    ids = sorted(rows)
    T = len(ids)
    M = np.zeros((T, pool), dtype=np.int8)
    for t, i in enumerate(ids):
        M[t, [x - 1 for x in rows[i]]] = 1
    start = max(300, T // 2)
    X = {t: feats(M, t, pool) for t in range(200, T)}
    hits = {n: [] for n in NAMES}
    fwd = {n: [] for n in NAMES}
    lr = gb = None
    from datetime import date as _d
    key = np.array([i % 2 if game == "lotto" else _d.fromisoformat(dates[i]).weekday() for i in ids])
    for t in range(start, T):
        past = M[:t]
        a, b = past[:-1], past[1:]
        p1 = (a * b).sum(0) / np.maximum(a.sum(0), 1)
        p0 = ((1 - a) * b).sum(0) / np.maximum((1 - a).sum(0), 1)
        if (t - start) % 50 == 0:
            Xs = np.concatenate([X[s] for s in range(200, t)])
            ys = np.concatenate([M[s] for s in range(200, t)])
            lr = LogisticRegression(max_iter=300, C=0.5).fit(Xs, ys)
            gb = HistGradientBoostingClassifier(max_iter=120, learning_rate=0.05, max_depth=4, random_state=0).fit(Xs, ys)
        scores = [past[-10:].sum(0), past[-30:].sum(0), past[-100:].sum(0), past.sum(0), -past[-100:].sum(0),
                  X[t][:, 5], past[-1] + 0.01 * past[-100:].mean(0), X[t][:, 8], np.where(past[-1] == 1, p1, p0),
                  lr.predict_proba(X[t])[:, 1], gb.predict_proba(X[t])[:, 1],
                  past[(t // 100) * 100:].sum(0) + 0.001 * past[-100:].sum(0), past[key[:t] == key[t]].sum(0),
                  np.random.RandomState(10_000 + t).rand(pool)]
        tie = np.random.RandomState(t).rand(pool) * 1e-9
        for n, s in zip(NAMES, scores):
            h = int(M[t, np.argsort(-(s.astype(float) + tie))[:k]].sum())
            hits[n].append(h)
            if dates[ids[t]] >= FORWARD_SINCE:
                fwd[n].append(h)
    exp = k * k / pool
    var = k * (k / pool) * (1 - k / pool) * (pool - k) / (pool - 1)
    p3 = sum(comb(k, i) * comb(pool - k, k - i) for i in range(3, k + 1)) / comb(pool, k)

    def summary(d):
        out = []
        for n, h in d.items():
            if not h:
                out.append({"name": n, "n": 0, "mean": None, "z": None, "hit3": None})
                continue
            h = np.array(h)
            out.append({"name": n, "n": len(h), "mean": round(float(h.mean()), 3),
                        "z": round(float((h.mean() - exp) / math.sqrt(var / len(h))), 2),
                        "hit3": round(float((h >= 3).mean() * 100), 2)})
        return out
    back = summary(hits)
    forward = summary(fwd)
    adopt = [x["name"] for x in forward if x["n"] >= ADOPT_N and x["z"] >= ADOPT_Z and x["name"] != "Chọn ngẫu nhiên"]
    return {"draws": T, "tested": T - start, "expected": round(exp, 3), "p3": round(p3 * 100, 2),
            "backtest": back, "forward": forward, "adopt": adopt,
            "best_z": max(x["z"] for x in back if x["name"] != "Chọn ngẫu nhiên")}


def main():
    out = {"forward_since": FORWARD_SINCE, "adopt_z": ADOPT_Z, "adopt_n": ADOPT_N, "tests": len(NAMES) - 1,
           "games": {g: run(g) for g in ("mega", "power", "lotto")}}
    (DATA / "algo_lab.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    print({g: (v["best_z"], v["adopt"]) for g, v in out["games"].items()})


if __name__ == "__main__":
    main()
