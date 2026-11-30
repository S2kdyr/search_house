#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大田区賃貸さがし（独立版）
毎晩1回、SUUMO / HOME'S / athome / CHINTAI を確認し、条件に合う物件だけを
data/listings.json に残し、docs/index.html を作り直す。標準ライブラリのみ。

使い方:
  python3 search.py              # 再確認 + 新規探索 + ページ生成
  python3 search.py --verify-only
  python3 search.py --page-only
"""
import json, re, sys, time, html as html_mod
import urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_FILE = ROOT / "data" / "listings.json"
DOCS_DIR = ROOT / "docs"
JST = timezone(timedelta(hours=9))
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept-Language": "ja,en;q=0.8",
        "Accept": "text/html,application/xhtml+xml"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            enc = r.headers.get_content_charset() or "utf-8"
            return r.status, raw.decode(enc, errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return None, ""


def page_text(html_src):
    s = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", html_src)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html_mod.unescape(s)
    return re.sub(r"\s+", " ", s)


def yen(text, *labels):
    for lab in labels:
        m = re.search(lab + r"[^0-9]{0,12}([0-9,]+(?:\.[0-9]+)?)\s*万円", text)
        if m:
            return int(float(m.group(1).replace(",", "")) * 10000)
        m = re.search(lab + r"[^0-9]{0,12}([0-9,]{5,})\s*円", text)
        if m:
            return int(m.group(1).replace(",", ""))
    return None


def parse_detail(text):
    d = {}
    d["rent"] = yen(text, "賃料", "家賃")
    d["managementFee"] = yen(text, "管理費", "共益費") or 0
    m = re.search(r"(1R|ワンルーム|[1-9][KDLR]+)\b", text)
    d["layout"] = m.group(1) if m else None
    m = re.search(r"([0-9]{2,3}(?:\.[0-9]+)?)\s*(?:㎡|m²|平米)", text)
    d["areaSqm"] = float(m.group(1)) if m else None
    m = re.search(r"([0-9]+)階\s*/\s*([0-9]+)階建", text)
    if m:
        d["floor"], d["totalFloors"] = int(m.group(1)), int(m.group(2))
    else:
        d["floor"] = d["totalFloors"] = None
    if re.search(r"鉄筋コンクリート|RC造|SRC|鉄骨鉄筋", text):
        d["structureGroup"] = "rc"
    elif re.search(r"軽量鉄骨|鉄骨造|鉄骨|ALC", text):
        d["structureGroup"] = "steel"
    elif "木造" in text:
        d["structureGroup"] = "wood"
    else:
        d["structureGroup"] = None
    d["bathSeparate"] = bool(re.search(r"バス・トイレ別|バストイレ別|セパレート|浴室トイレ別", text))
    m = re.search(r"([^\s　]{2,20}駅)\s*(?:徒歩)?\s*([0-9]+)分", text)
    if m:
        d["station"], d["walkMinutes"] = m.group(1), int(m.group(2))
    return d


RENT_CARD_PATTERNS = [
    r"家賃[^。]{0,30}(クレジット|カード)[^。]{0,10}(払い|決済)?(可|OK)",
    r"(クレジット|カード)[^。]{0,20}家賃",
    r"家賃・初期費用[^。]{0,20}(カード|クレジット)",
    r"家賃/初期費用[^。]{0,20}(カード|クレジット)",
]
INITIAL_CARD_PATTERNS = [
    r"初期費用[^。]{0,30}(クレジット|カード)[^。]{0,10}(払い|決済)?(可|OK)",
    r"(クレジット|カード)[^。]{0,20}初期費用",
    r"家賃・初期費用[^。]{0,20}(カード|クレジット)",
    r"家賃/初期費用[^。]{0,20}(カード|クレジット)",
]
BOTH_PATTERNS = [
    r"家賃・初期費用(とも|も)?[^。]{0,30}(カード|クレジット)[^。]{0,10}(決済|払い)?可",
    r"家賃/初期費用(とも|も)?[^。]{0,30}(カード|クレジット)[^。]{0,10}(決済|払い)?可",
]


def card_status(text):
    both = any(re.search(p, text) for p in BOTH_PATTERNS)
    rent = both or any(re.search(p, text) for p in RENT_CARD_PATTERNS)
    init = both or any(re.search(p, text) for p in INITIAL_CARD_PATTERNS)
    if "家賃クレジット払い可" in text:
        rent = True
    if "初期費用クレジット払い可" in text:
        init = True
    return ("ok" if rent else "unknown"), ("ok" if init else "unknown")


DUO_LAYOUTS = {"1LDK", "2K", "2DK", "2LDK", "3K", "3DK", "3LDK", "4LDK"}

# 2026-12-01 追加: JR京浜東北線の対象駅（この駅が最寄りで徒歩15分以内なら対象）
KEIHIN_STATIONS = ["大森", "大井町", "川崎", "鶴見", "新子安"]
MAX_WALK_MINUTES = 15


def qualifies(d, rent_card, init_card, category):
    if rent_card != "ok" or init_card != "ok":
        return False
    if d.get("rent") is None:
        return False
    if category == "solo" and d["rent"] > 80000:
        return False
    if category == "duo":
        if d["rent"] > 140000:
            return False
        if d.get("layout") not in DUO_LAYOUTS:
            return False
    if d.get("layout") in ("1R", "ワンルーム"):
        return False
    if d.get("areaSqm") is not None and d["areaSqm"] < 20:
        return False
    if d.get("floor") is not None and d["floor"] < 2:
        return False
    if d.get("walkMinutes") is not None and d["walkMinutes"] > MAX_WALK_MINUTES:
        return False
    if d.get("structureGroup") == "wood":
        return False
    if "ユニットバス" in (d.get("_raw") or "") and not d.get("bathSeparate"):
        return False
    return True


SEARCH_PAGES = [
    # (サイト名, 検索ページURL, 詳細URLの正規表現, 必須の最寄り駅リスト or None)
    # None = 大田区の一覧（従来範囲）。駅リストがある場合は、その駅が最寄りの物件だけを対象にする
    ("HOME'S",
     "https://www.homes.co.jp/chintai/tokyo/ota-city/list/",
     r"https://www\.homes\.co\.jp/chintai/room/[0-9a-f]{20,}/", None),
    ("athome",
     "https://www.athome.co.jp/chintai/tokyo/ota-city/list/",
     r"https://www\.athome\.co\.jp/chintai/[0-9]{6,}/", None),
    ("CHINTAI",
     "https://www.chintai.net/tokyo/area/13111/list/",
     r"https://www\.chintai\.net/detail/bk/[A-Za-z0-9]+/", None),
    ("SUUMO",
     "https://suumo.jp/chintai/tokyo/sc_ota/",
     r"https://suumo\.jp/chintai/jnc_[0-9]+/", None),
    # --- 2026-12-01 拡張: JR京浜東北線（大森・大井町・川崎・鶴見・新子安）徒歩15分以内 ---
    ("athome",
     "https://www.athome.co.jp/chintai/tokyo/shinagawa-city/list/",
     r"https://www\.athome\.co\.jp/chintai/[0-9]{6,}/", ["大井町", "大森"]),
    ("athome",
     "https://www.athome.co.jp/chintai/kanagawa/kawasaki-city/list/",
     r"https://www\.athome\.co\.jp/chintai/[0-9]{6,}/", ["川崎"]),
    ("athome",
     "https://www.athome.co.jp/chintai/kanagawa/yokohama-city/list/",
     r"https://www\.athome\.co\.jp/chintai/[0-9]{6,}/", ["鶴見", "新子安"]),
    ("CHINTAI",
     "https://www.chintai.net/tokyo/area/13109/list/",
     r"https://www\.chintai\.net/detail/bk/[A-Za-z0-9]+/", ["大井町", "大森"]),
    ("CHINTAI",
     "https://www.chintai.net/kanagawa/area/14131/list/",
     r"https://www\.chintai\.net/detail/bk/[A-Za-z0-9]+/", ["川崎"]),
    ("CHINTAI",
     "https://www.chintai.net/kanagawa/area/14102/list/",
     r"https://www\.chintai\.net/detail/bk/[A-Za-z0-9]+/", ["鶴見"]),
    ("CHINTAI",
     "https://www.chintai.net/kanagawa/area/14103/list/",
     r"https://www\.chintai\.net/detail/bk/[A-Za-z0-9]+/", ["新子安"]),
    ("SUUMO",
     "https://suumo.jp/chintai/tokyo/sc_shinagawa/",
     r"https://suumo\.jp/chintai/jnc_[0-9]+/", ["大井町", "大森"]),
]
MAX_NEW_PER_SITE = 15


def discover(known_urls):
    found = {}   # url -> (source, required_stations or None)
    site_ok = {}
    for name, search_url, pattern, required in SEARCH_PAGES:
        status, body = fetch(search_url)
        site_ok[name] = site_ok.get(name, True) and status == 200
        if status != 200:
            continue
        for url in sorted(set(re.findall(pattern, body))):
            url = url.split("?")[0]
            if url not in known_urls and url not in found:
                found[url] = (name, required)
        time.sleep(1)
    return found, site_ok


def load_data():
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {"listings": [], "runs": [], "updatedAt": None}


def save_data(data):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def verify_and_discover(data, do_discover=True):
    now = datetime.now(JST)
    today = now.date().isoformat()
    known = {l["sourceUrl"]: l for l in data["listings"]}
    counts = {"kept": 0, "excluded": 0, "gone": 0, "unreachable": 0, "new": 0}
    site_ok = {}
    for l in data["listings"]:
        if l["status"] == "gone":
            continue
        status, body = fetch(l["sourceUrl"])
        site_ok[l["source"]] = site_ok.get(l["source"], True) and status is not None
        if status in (404, 410):
            l["status"] = "gone"
            l["notes"] = (l.get("notes") or "") + " 掲載終了を確認。"
            counts["gone"] += 1
        elif status == 200 and body:
            text = page_text(body)
            rc, ic = card_status(text)
            if rc == "ok" and ic == "ok":
                l["status"] = "active"
                l["lastSeenAt"] = today
                counts["kept"] += 1
            else:
                l["status"] = "excluded"
                counts["excluded"] += 1
        else:
            counts["unreachable"] += 1
        time.sleep(1)
    if do_discover:
        found, dok = discover(set(known))
        site_ok.update(dok)
        per_site = {}
        for url, (source, required) in found.items():
            if per_site.get(source, 0) >= MAX_NEW_PER_SITE:
                continue
            per_site[source] = per_site.get(source, 0) + 1
            status, body = fetch(url)
            if status != 200 or not body:
                continue
            text = page_text(body)
            d = parse_detail(text)
            d["_raw"] = text
            if required:
                st = d.get("station") or ""
                if not any(s in st for s in required):
                    continue
            rc, ic = card_status(text)
            cat = None
            if qualifies(d, rc, ic, "solo"):
                cat = "solo"
            elif qualifies(d, rc, ic, "duo"):
                cat = "duo"
            if not cat or d.get("rent") is None:
                continue
            m = re.search(r"<title>([^<]+)</title>", body)
            name = (m.group(1).split("|")[0].split("｜")[0].strip() if m else "名称不明")[:40]
            data["listings"].append({
                "name": name, "source": source, "sourceUrl": url, "category": cat,
                "rent": d["rent"], "managementFee": d.get("managementFee") or 0,
                "layout": d.get("layout"), "areaSqm": d.get("areaSqm"),
                "floor": d.get("floor"), "totalFloors": d.get("totalFloors"),
                "station": d.get("station"), "walkMinutes": d.get("walkMinutes"),
                "structure": d.get("structureGroup"), "rentCard": rc, "initialCard": ic,
                "status": "active", "isNew": True,
                "firstSeenAt": today, "lastSeenAt": today,
                "notes": "独立版スクリプトで新規検出。詳細はリンク先で確認してください。"})
            counts["new"] += 1
            time.sleep(1)
    for l in data["listings"]:
        if l["status"] == "active" and l.get("firstSeenAt") != today:
            l["isNew"] = False
    active = sum(1 for l in data["listings"] if l["status"] == "active")
    note = (f"再確認: 継続{counts['kept']}件 / 対象外{counts['excluded']}件 / "
            f"掲載終了{counts['gone']}件 / 確認できず{counts['unreachable']}件 / 新規{counts['new']}件")
    data["runs"].insert(0, {
        "runAt": now.isoformat(timespec="seconds"), "status": "success",
        "newCount": counts["new"], "goneCount": counts["gone"],
        "totalActive": active, "note": note,
        "sources": [{"name": k, "ok": bool(v)} for k, v in sorted(site_ok.items())]})
    data["runs"] = data["runs"][:60]
    data["updatedAt"] = now.isoformat(timespec="seconds")
    return counts


def yen_fmt(n):
    return f"{n:,}円" if isinstance(n, (int, float)) else "—"


def render_page(data):
    active = [l for l in data["listings"] if l["status"] == "active"]
    gone = [l for l in data["listings"] if l["status"] == "gone"]

    def card(l):
        total = (l.get("rent") or 0) + (l.get("managementFee") or 0)
        floor = f"{l.get('floor')}階/{l.get('totalFloors')}階建" if l.get("floor") else "—"
        top = " ・最上階" if l.get("floor") and l.get("floor") == l.get("totalFloors") else ""
        new = '<span class="badge">新規</span>' if l.get("isNew") else ""
        if l.get("isFavorite"):
            new += ' <span class="badge" style="background:#1e7d32">本命</span>'
        return f"""<article class="card" data-cat="{l.get('category')}">
<h2>{html_mod.escape(l.get('name') or '')} {new}</h2>
<p class="price">{yen_fmt(l.get('rent'))} ＋管理費{yen_fmt(l.get('managementFee'))} ＝ <strong>{yen_fmt(total)}</strong></p>
<p>{html_mod.escape(l.get('station') or '')} 徒歩{l.get('walkMinutes') or '—'}分 / {html_mod.escape(l.get('layout') or '')} {l.get('areaSqm') or '—'}㎡ / {floor}{top}</p>
<p>構造 {html_mod.escape(str(l.get('structure') or '—'))} / 築{l.get('builtYear') or '—'}年 / 敷 {html_mod.escape(str(l.get('deposit') or '—'))} ・ 礼 {html_mod.escape(str(l.get('keyMoney') or '—'))}</p>
<p class="card-ok">家賃・初期費用ともカード決済可（確認済み）</p>
<p class="notes">{html_mod.escape(l.get('notes') or '')}</p>
<p><a href="{html_mod.escape(l.get('sourceUrl') or '#')}" rel="noreferrer noopener" target="_blank">詳細を見る（{html_mod.escape(l.get('source') or '')}）</a></p>
</article>"""

    runs_html = "".join(
        f"<li>{html_mod.escape(r.get('runAt', '')[:16].replace('T', ' '))} — "
        f"新規{r.get('newCount', 0)}件 ・ 掲載中{r.get('totalActive', 0)}件<br>"
        f"<span>{html_mod.escape(r.get('note') or '')}</span></li>"
        for r in data.get("runs", [])[:14])
    cards = "\n".join(card(l) for l in active) or "<p>現在、条件に合う掲載中の物件はありません。</p>"
    gone_html = "".join(f"<li>{html_mod.escape(l.get('name') or '')}（掲載終了）</li>" for l in gone)
    updated = (data.get("updatedAt") or "")[:16].replace("T", " ")
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
<title>大田区賃貸さがし</title>
<style>
body{{font-family:-apple-system,'Hiragino Sans',sans-serif;margin:0;background:#f6f6f4;color:#222}}
header{{padding:16px;background:#fff;border-bottom:1px solid #ddd;position:sticky;top:0}}
h1{{font-size:19px;margin:0 0 6px}}
.tabs button{{font-size:15px;padding:8px 14px;margin-right:6px;border-radius:999px;border:1px solid #999;background:#fff}}
.tabs button.on{{background:#333;color:#fff}}
main{{padding:12px;max-width:720px;margin:0 auto}}
.card{{background:#fff;border-radius:12px;padding:14px;margin:0 0 12px;box-shadow:0 1px 3px rgba(0,0,0,.08)}}
.card h2{{font-size:16px;margin:0 0 6px}}
.card p{{margin:4px 0;font-size:14px;line-height:1.5}}
.price strong{{font-size:16px}}
.badge{{background:#c0392b;color:#fff;font-size:11px;padding:2px 7px;border-radius:999px;vertical-align:middle}}
.card-ok{{color:#1e7d32;font-weight:600}}
.notes{{color:#555}}
a{{color:#1565c0}}
section{{background:#fff;border-radius:12px;padding:14px;margin:0 0 12px}}
li{{font-size:13px;margin:6px 0}} li span{{color:#555}}
</style></head><body>
<header><h1>大田区賃貸さがし</h1>
<div>最終更新 {updated} ・ 掲載中 {len(active)}件 ・ 毎晩深夜に自動検索</div>
<div class="tabs" style="margin-top:8px">
<button id="b-solo" class="on" onclick="show('solo')">一人暮らし（8万円以内）</button>
<button id="b-duo" onclick="show('duo')">同棲向け（14万円まで）</button>
</div></header>
<main>
<div id="cards">{cards}</div>
<section><h2 style="font-size:15px">検索履歴</h2><ul>{runs_html}</ul></section>
<section><h2 style="font-size:15px">掲載終了</h2><ul>{gone_html or '<li>なし</li>'}</ul></section>
<p style="font-size:12px;color:#777">条件: 大田区（池上線・多摩川線優先）＋JR京浜東北線の大森・大井町・川崎・鶴見・新子安／駅徒歩15分以内／2階以上／20㎡以上／1R除外／バス・トイレ別／木造除外／家賃・初期費用ともカード決済可が必須。空室の最終確認は不動産会社への問い合わせ時に行ってください。</p>
</main>
<script>
function show(cat){{
  document.querySelectorAll('.card').forEach(c=>{{c.style.display = c.dataset.cat===cat ? '' : 'none'}});
  document.getElementById('b-solo').classList.toggle('on', cat==='solo');
  document.getElementById('b-duo').classList.toggle('on', cat==='duo');
}}
show('solo');
</script></body></html>"""


def main():
    args = sys.argv[1:]
    data = load_data()
    if "--page-only" not in args:
        verify_and_discover(data, do_discover="--verify-only" not in args)
        save_data(data)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "index.html").write_text(render_page(data), encoding="utf-8")
    print("done:", data.get("updatedAt"))


if __name__ == "__main__":
    main()
