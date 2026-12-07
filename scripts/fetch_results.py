#!/usr/bin/env python3
"""Lấy jackpot và số giải từng hạng từ các trang kết quả công khai, ghi vào data/.

Chạy bằng GitHub Actions nên không tốn token Claude. Chỉ thêm kỳ mới hoặc bổ sung kỳ còn thiếu số liệu.
"""
import html
import json
import math
import re
import sys
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
AGENT = "Mozilla/5.0 (compatible; vietlott-dashboard/1.0)"
SOURCES = {
    "mega": "https://xosodaiphat.com/xs-mega-xo-so-mega-645.html",
    "power": "https://xosodaiphat.com/xs-power-xo-so-power-655.html",
    "mega_xskt": "https://xskt.com.vn/xsmega645",
    "power_xskt": "https://xskt.com.vn/xspower",
    "lotto": ["https://xskt.com.vn/xslotto-5-35", "https://www.minhchinh.com/xo-so-dien-toan-lotto-535.html"],
}


def text_of(url):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=40) as res:
        raw = res.read().decode("utf-8", "ignore")
    raw = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    raw = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw))


def num(s):
    return int(re.sub(r"[.,]", "", s))


def parse_mega(t):
    out = {}
    pat = (r"Kỳ (\d+): [^0-9]*(\d\d-\d\d-\d{4}) ((?:\d\d ){6})Các con số.*?Jackpot (\d+) ([\d.]+) "
           r"Giải 1 ([\d.]+) [\d.]+ Giải 2 ([\d.]+) [\d.]+ Giải 3 ([\d.]+) [\d.]+")
    for m in re.finditer(pat, t):
        i = int(m[1])
        d = m[2].split("-")
        out[i] = {"id": i, "date": f"{d[2]}-{d[1]}-{d[0]}", "numbers": [int(x) for x in m[3].split()],
                  "jackpot": num(m[5]), "jackpot_winners": int(m[4]), "g1": num(m[6]), "g2": num(m[7]), "g3": num(m[8])}
    return out


def parse_power(t):
    out = {}
    pat = (r"Kỳ (\d+): [^0-9]*(\d\d-\d\d-\d{4}) ((?:\d\d ){7})(?:[^0-9]*?)Jackpot 1 (?:[^0-9]*?)(\d+) ([\d.]+) "
           r"Jackpot 2 (?:[^0-9]*?)(\d+) ([\d.]+) Giải 1 (?:[^0-9]*?)([\d.]+) [\d.]+ Giải 2 (?:[^0-9]*?)([\d.]+) [\d.]+ "
           r"Giải 3 (?:[^0-9]*?)([\d.]+) [\d.]+")
    for m in re.finditer(pat, t):
        i = int(m[1])
        d = m[2].split("-")
        out[i] = {"id": i, "date": f"{d[2]}-{d[1]}-{d[0]}", "numbers": [int(x) for x in m[3].split()],
                  "jackpot": num(m[5]), "jackpot_winners": int(m[4]), "jackpot2": num(m[7]), "jackpot2_winners": int(m[6]),
                  "g1": num(m[8]), "g2": num(m[9]), "g3": num(m[10])}
    return out


def lotto_row(i, numbers, cells):
    w = [num(c[0]) for c in cells]
    v = [num(c[1]) for c in cells]
    row = {"id": i, "numbers": numbers, "jackpot": v[0], "jackpot_winners": w[0],
           "winners": dict(zip(("g1", "g2", "g3", "g4", "g5", "kk"), w[1:])),
           "values": dict(zip(("g1", "g2", "g3", "g4", "g5"), v[1:6]))}
    return row


def parse_xskt(t):
    out = {}
    pat = (r"#0*(\d+) \((?:13|21)h\) Kết quả ((?:\d\d ){6})Thống kê trúng giải Giải Trùng khớp Số người trúng Trị giá giải \(VNĐ\) "
           r"J\.pot ([\d,]+) ([\d,]+) G\.1 ([\d,]+) ([\d,]+) G\.2 ([\d,]+) ([\d,]+) G\.3 ([\d,]+) ([\d,]+) "
           r"G\.4 ([\d,]+) ([\d,]+) G\.5 ([\d,]+) ([\d,]+) KK ([\d,]+) ([\d,]+)")
    for m in re.finditer(pat, t):
        g = m.groups()
        cells = [(g[k], g[k + 1]) for k in range(2, 16, 2)]
        out[int(g[0])] = lotto_row(int(g[0]), [int(x) for x in g[1].split()], cells)
    return out


def parse_minhchinh(t):
    out = {}
    pat = (r"kỳ #(\d+) ngày \d\d/\d\d/\d{4} - Lúc \d\d:\d\d ((?:\d\d ){6}).{0,120}?Độc đắc ([\d,]+) ([\d,]+) "
           r"Giải nhất ([\d,]+) ([\d,]+) Giải nhì ([\d,]+) ([\d,]+) Giải ba ([\d,]+) ([\d,]+) "
           r"Giải tư ([\d,]+) ([\d,]+) Giải năm ([\d,]+) ([\d,]+) Giải kk ([\d,]+) ([\d,]+)")
    for m in re.finditer(pat, t):
        g = m.groups()
        cells = [(g[k], g[k + 1]) for k in range(2, 16, 2)]
        out[int(g[0])] = lotto_row(int(g[0]), [int(x) for x in g[1].split()], cells)
    return out


def complete(r):
    """Nguồn đã đăng đủ số người trúng. Ngay sau giờ quay, nguồn có thể mới có dãy số còn số người trúng bằng 0."""
    return bool(r.get("g3") or (r.get("winners") or {}).get("kk"))


def merge(rows, found, floor, fix_recent=False):
    """Thêm kỳ mới đã đủ số liệu, và thay kỳ đang thiếu số liệu bằng bản đầy đủ. Không đụng kỳ đã đủ số liệu."""
    by_id = {r["id"]: r for r in rows}
    added = []
    for i, r in sorted(found.items()):
        if not complete(r):
            continue
        old = by_id.get(i)
        partial = old is not None and not complete(old)
        changed = fix_recent and complete(r) and old is not None and i > floor - 6 and any(
            old.get(k) != r.get(k) for k in ("numbers", "jackpot", "jackpot_winners", "g1", "g2", "g3"))
        gap = fix_recent and old is None and i > floor - 6 and complete(r)  # kỳ gần đây bị thiếu thì bổ sung
        if (old is None and i > floor) or partial or changed or gap:
            by_id[i] = r
            added.append(i)
    return [by_id[i] for i in sorted(by_id)], added


def fix_split(rows, keys=(("jackpot", "jackpot_winners"), ("jackpot2", "jackpot2_winners"))):
    """Nguồn ghi số tiền mỗi người khi có nhiều người trúng. Đổi về tổng giá trị giải."""
    fixed = []
    for a, b in zip(rows, rows[1:]):
        for key, win in keys:
            if (b.get(win) or 0) >= 2 and a.get(win) == 0 and a.get(key) and b.get(key) and b[key] < a[key]:
                b[key] *= b[win]
                fixed.append(b["id"])
    return fixed


def parse_xskt_game(t, game, today=None):
    """Mega hoặc Power trên XSKT, nguồn thứ hai khi Xổ số Đại Phát chậm cập nhật số người trúng."""
    today = today or date.today()
    cell = r"([\d,]+) ([\d,]+)"
    head = r"ngày (\d\d)/(\d\d)[^#]{0,40}#0*(\d+) Kết quả ((?:\d\d ){6})"
    tail = r"Thống kê trúng giải Giải Trùng khớp Số người trúng Trị giá giải \(VNĐ\) "
    if game == "mega":
        pat = re.compile(head + tail + rf"J\.pot {cell} G\.1 {cell} G\.2 {cell} G\.3 {cell}")
    else:
        pat = re.compile(head + r"Số JP2 (\d\d) " + tail + rf"J\.pot {cell} Jpot2 {cell} G\.1 {cell} G\.2 {cell} G\.3 {cell}")
    out = {}
    for m in pat.finditer(t):
        g = list(m.groups())
        day, month, i = int(g.pop(0)), int(g.pop(0)), int(g.pop(0))
        year = today.year - (1 if month > today.month + 1 else 0)
        nums = [int(x) for x in g.pop(0).split()]
        if game == "power":
            nums.append(int(g.pop(0)))
        v = [num(x) for x in g]
        row = {"id": i, "date": date(year, month, day).isoformat(), "numbers": nums, "jackpot": v[1], "jackpot_winners": v[0]}
        if game == "power":
            row.update(jackpot2=v[3], jackpot2_winners=v[2])
            v = v[4:]
        else:
            v = v[2:]
        row.update(g1=v[0], g2=v[2], g3=v[4])
        out[i] = row
    return out


def combine(*sources, ref=None):
    """Gộp các nguồn theo kỳ, ưu tiên bản đã đủ số người trúng.

    Hai nguồn đều đủ mà số người trúng giải Ba lệch nhau (một nguồn gõ nhầm) thì chọn bản gần với
    mức của các kỳ trước (ref), vì số người trúng giải Ba giữa các kỳ liền nhau chỉ chênh vài chục phần trăm.
    """
    out = {}
    for found in sources:
        for i, r in found.items():
            old = out.get(i)
            if old is None or (not complete(old) and complete(r)):
                out[i] = r
            elif ref and complete(old) and complete(r) and old.get("g3") and r.get("g3") and old["g3"] != r["g3"]:
                if abs(math.log(r["g3"] / ref)) < abs(math.log(old["g3"] / ref)):
                    out[i] = r
    return out


def g3_ref(rows):
    vals = sorted(r["g3"] for r in rows[-8:] if r.get("g3"))
    return vals[len(vals) // 2] if vals else None


DRAW_DAYS = {"mega": (2, 4, 6), "power": (1, 3, 5)}
RAW_FILE = {"mega": "power645.jsonl", "power": "power655.jsonl"}


def expected_id(game, day, anchor):
    """Số kỳ đúng theo lịch quay: tính từ kỳ mốc (id, ngày) cộng số ngày quay ở giữa.

    Nguồn đôi khi đăng sai số kỳ lúc mới cập nhật (lệch 1 kỳ), nên mọi kỳ mới phải khớp lịch mới nhận.
    """
    aid, aday = anchor
    d, step = date.fromisoformat(aday), 1 if day >= aday else -1
    end, n = date.fromisoformat(day), aid
    while d != end:
        d += timedelta(days=step)
        if d.weekday() in DRAW_DAYS[game]:
            n += step
    return n if end.weekday() in DRAW_DAYS[game] else None


def raw_anchor(game):
    last = json.loads((DATA / "raw" / RAW_FILE[game]).read_text().splitlines()[-1])
    return int(last["id"]), last["date"]


def lotto_date(i):
    return (date(2025, 6, 29) + timedelta(days=(i - 1) // 2)).isoformat()


def main():
    report = {}
    jackpots = json.loads((DATA / "jackpots.json").read_text())
    for game, parser in (("mega", parse_mega), ("power", parse_power)):
        reads, errors = [], []
        for fn in (lambda: parser(text_of(SOURCES[game])), lambda: parse_xskt_game(text_of(SOURCES[game + "_xskt"]), game)):
            try:
                reads.append(fn())
            except Exception as e:
                errors.append(str(e)[:120])
            time.sleep(2)
        try:
            anchor = raw_anchor(game)
            ok = lambda r: r.get("date") and expected_id(game, r["date"], anchor) == r["id"]
            reads = [{i: r for i, r in found.items() if ok(r)} for found in reads]
            bad = [r["id"] for r in jackpots[game] if r["id"] > anchor[0] - 6 and not ok(r)]
            jackpots[game] = [r for r in jackpots[game] if r["id"] not in bad]  # bỏ kỳ đã ghi sai số kỳ
            found = combine(*reads, ref=g3_ref(jackpots[game]))
            if not found:
                raise RuntimeError("; ".join(errors) or "không đọc được nguồn")
            floor = jackpots[game][-1]["id"]
            jackpots[game], added = merge(jackpots[game], found, floor, fix_recent=len(reads) == 2)
            report[game] = {"read": len(found), "added": added, "split_fixed": fix_split(jackpots[game]), "errors": errors,
                            "wrong_id_removed": bad}
        except Exception as e:  # nguồn lỗi thì giữ nguyên dữ liệu, trang tự hiện cảnh báo
            report[game] = {"error": str(e)[:120]}
    (DATA / "jackpots.json").write_text(json.dumps(jackpots, ensure_ascii=False, indent=1) + "\n")

    store = json.loads((DATA / "lotto.json").read_text())
    found = {}
    errors = []
    reads = []
    for url, parser in zip(SOURCES["lotto"], (parse_xskt, parse_minhchinh)):
        try:
            reads.append(parser(text_of(url)))
        except Exception as e:
            errors.append(str(e)[:120])
        time.sleep(2)
    found = combine(*reads)
    floor = store["rows"][-1]["id"]
    for i, r in found.items():
        r["date"] = lotto_date(i)
    store["rows"], added = merge(store["rows"], found, floor)
    fix_split(store["rows"], (("jackpot", "jackpot_winners"),))
    (DATA / "lotto.json").write_text(json.dumps(store, ensure_ascii=False, indent=0) + "\n")
    report["lotto"] = {"read": len(found), "added": added, "errors": errors}
    print(json.dumps(report, ensure_ascii=False))
    if not any(report[g].get("read") for g in report):
        sys.exit("Không đọc được nguồn nào")


if __name__ == "__main__":
    main()
