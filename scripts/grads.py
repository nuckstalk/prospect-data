"""Graduated prospects. A prospect graduates at age 24 or at 25 NHL games, whichever comes first.
graduates.json holds:
  players = finished graduates, frozen the morning after (never recalculated once in here)
  ranks   = NucksTalk rankings order, to record where a graduate was ranked (update it with every re-rank)
  bio     = [birthday, draft year (0 = undrafted)] for every prospect
Any problem here is only printed by update.py; it can never stop the normal update."""
import json, os, datetime
from zoneinfo import ZoneInfo

FILE, AGE, NHL = "graduates.json", 24, 25
HIDE = {"GOJHL", "SJHL", "AJHL", "BCHL", "Latvia2"}   # same leagues the Portal's career tables hide


def _load(f, d):
    return json.load(open(f, encoding="utf-8")) if os.path.exists(f) else d


def _season(day):
    y = day.year if day.month >= 7 else day.year - 1
    return "%d-%02d" % (y, (y + 1) % 100)


def _n(x):
    try: return float(x)
    except Exception: return 0.0


def _rows(name, p, isg, career, stats, cur):
    """Every season: history from career.json, this season from the live numbers, Vancouver games from the NHL."""
    hist = [list(r) for r in ((career.get(name) or {}).get("rows") or []) if r[2] not in HIDE and r[0] != cur]
    now = [s for s in (p.get("splits") or [p]) if (s.get("gp") or 0) > 0 and (s.get("lg") or p.get("lg")) != "NHL"]
    n = next((x for x in stats.get("goalies" if isg else "skaters") or [] if x.get("name") == name and x.get("gp")), None)
    if n and isg:
        now.append({"team": "Vancouver Canucks", "lg": "NHL", "gp": n["gp"], "gaa": _n(n.get("gaa")), "svp": n.get("svp"), "rec": "%d-%d-%d" % (n.get("w") or 0, n.get("l") or 0, n.get("otl") or 0),
                    "toi": _n(n.get("ga")) * 60 / _n(n.get("gaa")) if _n(n.get("gaa")) else 0})
    elif n:
        now.append({"team": "Vancouver Canucks", "lg": "NHL", "gp": n["gp"], "g": n.get("g") or 0, "a": n.get("a") or 0, "tp": n.get("pts") or 0})
    out = hist
    for s in now:
        base = [cur, s.get("team") or p.get("team"), s.get("lg") or p.get("lg"), s["gp"]]
        if isg:
            w, l, o = ([int(_n(x)) for x in str(s.get("rec") or "0-0-0").split("-")] + [0, 0, 0])[:3]
            toi, gaa, sv = _n(s.get("toi")), _n(s.get("gaa")), _n(s.get("svp"))
            ga = round(gaa * toi / 60); sa = round(ga / (1 - sv)) if ga and 0 < sv < 1 else 0
            out.append(base + [w, l, o, gaa, s.get("svp") or "", ga, sa, toi])
        else:
            out.append(base + [s.get("g") or 0, s.get("a") or 0, s["tp"] if s.get("tp") is not None else (s.get("g") or 0) + (s.get("a") or 0)])
    return sorted(out, key=lambda r: r[0]), hist, n


def status(data, today=None):
    """{name: {on, last, why, rows}} for everyone who has graduated. last = his last day as a prospect."""
    today = today or datetime.datetime.now(ZoneInfo("America/Vancouver")).date()
    G, career, stats, cur = _load(FILE, {}), _load("career.json", {}), _load("stats.json", {}), _season(today)
    out = {}
    for name, x in (G.get("players") or {}).items():
        d = datetime.date.fromisoformat(x["on"])
        out[name] = dict(x, last=(d if x["why"].endswith("GAMES") else d - datetime.timedelta(days=1)).isoformat())
    for grp in ("skaters", "goalies"):
        for name, p in (data.get(grp) or {}).items():
            if name in out: continue
            isg = grp == "goalies"
            born, yr = (G.get("bio") or {}).get(name, [None, 0])
            rows, hist, n = _rows(name, p, isg, career, stats, cur)
            before = sum(int(r[3]) for r in rows if r[2] == "NHL" and r[0] != cur)
            total = before + int((n or {}).get("gp") or 0)
            on = why = None
            if total >= NHL and n and len(n.get("log") or []) == n["gp"] and NHL - before > 0:
                first = list(reversed(n["log"]))[:NHL - before]      # his games up to number 25
                on, why = first[-1][0], "%d NHL GAMES" % NHL
                if not isg:
                    r = next(r for r in rows if r[2] == "NHL" and r[0] == cur)
                    r[3:7] = [len(first), sum(g[1] for g in first), sum(g[2] for g in first), sum(g[1] + g[2] for g in first)]
            if born:
                b = datetime.date.fromisoformat(born); y = b.year + AGE
                bd = datetime.date(y, 3, 1) if (b.month, b.day) == (2, 29) and y % 4 else b.replace(year=y)
                if today >= bd and (on is None or bd.isoformat() <= on): on, why = bd.isoformat(), "AGED OUT AT %d" % AGE
            if not on: continue
            start = yr or next((int(r[0][:4]) for r in rows if r[1] in ("Vancouver Canucks", "Abbotsford Canucks")), 0)
            d = datetime.date.fromisoformat(on)
            out[name] = {"on": on, "why": why, "rows": [r for r in rows if int(r[0][:4]) >= start],
                         "last": (d if why.endswith("GAMES") else d - datetime.timedelta(days=1)).isoformat()}
    return out


def freeze(data, now=None):
    """Freeze new graduates and take graduates' later games out of Prospect Watch."""
    now = now or datetime.datetime.now(ZoneInfo("America/Vancouver"))
    G, st = _load(FILE, {}), status(data, now.date())
    done = G.setdefault("players", {}); new = False
    for name, x in sorted(st.items(), key=lambda kv: kv[1]["on"]):
        if name in done: continue
        # the morning after his last prospect game day, so late scoring changes are in
        if now < datetime.datetime.combine(datetime.date.fromisoformat(x["last"]) + datetime.timedelta(days=1), datetime.time(10), ZoneInfo("America/Vancouver")): continue
        if not (_load("career.json", {}).get(name) or {}).get("rows"): print("graduates:", name, "has no career rows yet, not frozen"); continue
        left = [n for n in G.get("ranks") or [] if n not in done]
        e = {"on": x["on"], "why": x["why"], "rows": x["rows"]}
        if name in left: e["rank"] = left.index(name) + 1
        done[name] = e; new = True
        print("graduates: frozen", name, x["on"], x["why"], "rank", e.get("rank"))
    if new: json.dump(G, open(FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for d in data.get("watch") or []:
        d["items"] = [i for i in d["items"] if i["name"] not in st or d["date"] <= st[i["name"]]["last"]]
    data["watch"] = [d for d in data.get("watch") or [] if d["items"]]
