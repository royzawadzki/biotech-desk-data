"""Biotech Desk data job: prices (yfinance) + Endpoints headlines (RSS).

Writes data/prices.json and data/news.json. Run by .github/workflows/update.yml.
"""
import json, os, sys, time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import feedparser
import requests

UA = "BiotechDesk/1.0 (personal dashboard; +https://github.com)"
NOW = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
os.makedirs("data", exist_ok=True)


def tickers():
    with open("tickers.txt") as f:
        return [l.strip().upper() for l in f if l.strip() and not l.startswith("#")]


# ---------------- prices ----------------
def prices():
    import pandas as pd
    import yfinance as yf

    syms = tickers()
    df = yf.download(syms, period="2y", interval="1d", auto_adjust=False,
                     group_by="ticker", progress=False, threads=True)
    q, closes, missing = {}, {}, []
    for s in syms:
        try:
            c = df[s]["Close"].dropna()
        except Exception:
            c = pd.Series(dtype=float)
        if len(c) < 2:
            missing.append(s)
            continue
        p, pc = float(c.iloc[-1]), float(c.iloc[-2])
        q[s] = {"p": round(p, 4), "pc": round(pc, 4),
                "pct": round((p / pc - 1) * 100, 2), "at": NOW,
                "d": c.index[-1].strftime("%Y-%m-%d")}
        # daily closes (unadjusted), last ~500 sessions
        closes[s] = {d.strftime("%Y-%m-%d"): round(float(v), 4) for d, v in c.tail(500).items()}
    out = {"asOf": NOW, "source": "yfinance", "q": q, "closes": closes, "missing": missing}
    with open("data/prices.json", "w") as f:
        json.dump(out, f, separators=(",", ":"))
    # Small file the dashboard reads every run: latest quote + last 6 closes per ticker.
    lines = [f"asOf {NOW}", "SYM|last|prevClose|pct|lastBarDate|recentCloses(date=close;...)"]
    for s_, v in sorted(q.items()):
        rc = ";".join(f"{d}={c}" for d, c in list(closes[s_].items())[-6:])
        lines.append(f"{s_}|{v['p']}|{v['pc']}|{v['pct']}|{v['d']}|{rc}")
    lines.append("missing " + ",".join(missing))
    with open("data/quotes.txt", "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"prices: {len(q)} ok, missing {missing}")


# ---------------- news ----------------
FEEDS = {
    "Endpoints": "https://endpoints.news/feed/",
}


def get_feed(url):
    """Plain request first; if refused, load it once in headless Chrome."""
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
        if r.ok and "<rss" in r.text[:2000]:
            return r.text
        print(f"plain request to {url} returned {r.status_code}; trying browser")
    except Exception as e:
        print(f"plain request to {url} failed: {e}; trying browser")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page()
            resp = pg.goto(url, wait_until="load", timeout=45000)
            body = resp.text() if resp else ""
            b.close()
        if "<rss" in body[:2000]:
            return body
        print(f"browser did not get an RSS feed from {url} (blocked or changed)")
    except Exception as e:
        print(f"browser fetch failed for {url}: {e}")
    return None


def news():
    path = "data/news.json"
    old = []
    if os.path.exists(path):
        try:
            old = json.load(open(path)).get("items", [])
        except Exception:
            old = []
    seen = {i["u"] for i in old}
    items, status = list(old), {}
    for name, url in FEEDS.items():
        xml = get_feed(url)
        if not xml:
            status[name] = "failed"
            continue
        n = 0
        for e in feedparser.parse(xml).entries:
            u = e.get("link")
            if not u or u in seen:
                continue
            try:
                at = parsedate_to_datetime(e.get("published")).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except Exception:
                at = NOW
            items.append({"s": name, "t": e.get("title", "").strip(), "u": u, "at": at,
                          "cat": [t.get("term") for t in e.get("tags", [])]})
            seen.add(u)
            n += 1
        status[name] = f"ok (+{n})"
    items.sort(key=lambda i: i["at"], reverse=True)
    json.dump({"asOf": NOW, "status": status, "items": items[:300]}, open(path, "w"), separators=(",", ":"))
    print("news:", status)


if __name__ == "__main__":
    what = sys.argv[1:] or ["prices", "news"]
    for w in what:
        try:
            {"prices": prices, "news": news}[w]()
        except Exception as e:  # keep the other job running
            print(f"{w} failed: {e}")
