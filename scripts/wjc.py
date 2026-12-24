"""World Juniors: fills in wjc.json by itself during the tournament (scores, standings, playoff games, player stats, final results).
Source: EliteProspects (the same site update.py reads). It never touches a player's "status" - that stays hand-edited.
If a page can't be read or looks wrong, the old numbers stay. "_auto" in wjc.json says when it last worked and what it saw."""
import datetime, json, re, unicodedata, urllib.request
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup

BASE, SEASON, LAST = "https://www.eliteprospects.com", "2026-2027", "2025-2026"
UTC, PT = datetime.timezone.utc, ZoneInfo("America/Vancouver")
NOW = datetime.datetime.now(UTC)
TEAMS = {"CAN": (1618, "canada"), "CZE": (1601, "czechia"), "FIN": (1608, "finland"), "GER": (1668, "germany"), "LAT": (1645, "latvia"),
         "NOR": (1614, "norway"), "SVK": (1634, "slovakia"), "SWE": (756, "sweden"), "SUI": (1672, "switzerland"), "USA": (1624, "usa")}
CODE = {v[1]: k for k, v in TEAMS.items()}
# playoff start times (UTC) -> round, city
SLOTS = {"2027-01-02T16:00:00Z": ("Relegation", "Edmonton"), "2027-01-02T18:00:00Z": ("Quarterfinal", "Red Deer"),
         "2027-01-02T20:30:00Z": ("Quarterfinal", "Edmonton"), "2027-01-02T23:00:00Z": ("Quarterfinal", "Red Deer"),
         "2027-01-03T01:30:00Z": ("Quarterfinal", "Edmonton"), "2027-01-04T21:30:00Z": ("Semifinal", "Edmonton"),
         "2027-01-05T01:30:00Z": ("Semifinal", "Edmonton"), "2027-01-05T21:30:00Z": ("Bronze", "Edmonton"), "2027-01-06T01:30:00Z": ("Gold", "Edmonton")}
GLINK = re.compile(r"/league/wjc-20/game/(\d+)/(\d{4}-\d\d-\d\d)-([a-z-]+)-u20-vs-([a-z-]+)-u20")


def fetch(url):
    """Plain request first; if the site refuses GitHub's servers, retry the way update.py does."""
    hd = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
          "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9", "Cache-Control": "no-cache"}
    errs = []
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=hd), timeout=30).read().decode("utf-8", "replace")
    except Exception as e:
        errs.append(str(e)[:50])
    from curl_cffi import requests as cr
    for imp in ("chrome", "safari", "edge"):
        try:
            r = cr.get(url, impersonate=imp, timeout=30, headers={"Accept-Language": "en-US,en;q=0.9"})
            if r.status_code == 200 and r.text: return r.text
            errs.append("HTTP " + str(r.status_code))
        except Exception as e:
            errs.append(str(e)[:50])
    raise Exception("; ".join(errs))


def page(path):
    return BeautifulSoup(fetch(BASE + path + ("&" if "?" in path else "?") + "cb=" + NOW.strftime("%m%d%H%M")), "html.parser")


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", s)


def utc(s): return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))


def iso(d): return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_scores(soup):
    """Results page -> [{id, date, a, b (page names), sa, sb, ot, href}]"""
    out = {}
    for a in soup.find_all("a", href=GLINK):
        m = GLINK.search(a["href"]); row = a.find_parent("tr")
        s = re.search(r"(\d+)\s*[-\u2013]\s*(\d+)", a.get_text(" ", strip=True))
        if not s or row is None: continue
        cell = a.find_parent(["td", "th"]).get_text(" ", strip=True).upper()
        out[m[1]] = {"id": m[1], "date": m[2], "a": m[3], "b": m[4], "sa": int(s[1]), "sb": int(s[2]),
                     "ot": "SO" if re.search(r"\bSO\b", cell) else "OT" if re.search(r"\bOT\b", cell) else "", "href": m[0]}
    return list(out.values())


def read_team(soup, season):
    """Team stats page -> {name: (gp, g, a)}, World Juniors rows of this season only."""
    out = {}
    for t in soup.find_all("table"):
        cap = t.find("caption"); cap = cap.get_text(" ", strip=True) if cap else ""
        if "Skater" not in cap or season not in cap: continue
        on = False
        for tr in t.find_all("tr"):
            pl = tr.find("a", href=re.compile(r"/player/\d+"))
            if not pl:
                lg = tr.find("a", href=re.compile(r"/league/"))
                if lg: on = bool(re.search(r"/league/wjc-20(?:[/?#]|$)", lg["href"]))
                continue
            if not on: continue
            v = [c.get_text(" ", strip=True) for c in pl.find_parent(["td", "th"]).find_next_siblings(["td", "th"])]
            while v and v[0] == "": v = v[1:]
            if len(v) < 4: continue
            try: gp, g, a, tp = (0 if x in ("-", "", "\u2013") else int(x) for x in v[:4])
            except ValueError: continue
            if tp != g + a: print("skipped (points don't add up):", pl.get_text(strip=True), v[:4]); continue
            out[re.sub(r"\s*\([^)]*\)\s*$", "", pl.get_text(" ", strip=True))] = (gp, g, a)
    return out


ZONES = {"UTC": 0, "GMT": 0, "MST": -7, "MDT": -6, "CST": -6, "CDT": -5, "EST": -5, "EDT": -4, "PST": -8, "PDT": -7}


def read_game(soup, date):
    """Game page heading -> (is it final?, start time in UTC or None)"""
    h = soup.find("h1"); txt = h.get_text(" ", strip=True) if h else ""
    m = re.search(r"([A-Z][a-z]{2}) (\d{1,2})(?:, ?(\d{4}))?\s*(\d{1,2}):(\d\d)\s*([AP])M\s*([A-Z]{3})(?:([+-])(\d{1,2})(?::?(\d\d))?)?", txt)
    when = None
    if m and m[7] in ZONES:
        off = ZONES[m[7]] * 60
        if m[8]: off = (int(m[9]) * 60 + int(m[10] or 0)) * (1 if m[8] == "+" else -1)
        mon = "JanFebMarAprMayJunJulAugSepOctNovDec".index(m[1]) // 3 + 1
        when = datetime.datetime(int(date[:4]), mon, int(m[2]), int(m[4]) % 12 + (12 if m[6] == "P" else 0), int(m[5]), tzinfo=UTC) - datetime.timedelta(minutes=off)
        if abs((when - utc(date + "T20:00:00Z")).total_seconds()) > 36 * 3600: when = None
    return "Final" in txt, when


def day_gap(x, y): return abs((datetime.date.fromisoformat(x) - datetime.date.fromisoformat(y)).days)


def find_game(games, date, a, b):
    return next((g for g in games if {g["a"], g["b"]} == {a, b} and day_gap(g["date"], date) <= 1), None)


def is_final(g): return str(g.get("status", "")).upper() == "FINAL"


def add_playoff(w, r, when):
    lt = when.astimezone(PT)
    near = min(SLOTS, key=lambda s: abs((utc(s) - when).total_seconds()))
    rnd, city = SLOTS[near] if abs((utc(near) - when).total_seconds()) <= 3600 else ("Playoffs", "Edmonton" if when > utc("2027-01-04T00:00:00Z") else "")
    g = {"date": lt.strftime("%Y-%m-%d"), "time": lt.strftime("%I:%M %p").lstrip("0"), "utc": iso(when), "a": CODE[r["a"]], "b": CODE[r["b"]],
         "group": "", "round": rnd, "city": city, "sa": None, "sb": None, "status": ""}
    w["games"].append(g); w["games"].sort(key=lambda x: x["utc"])
    print("playoff game added:", g["date"], g["time"], g["a"], g["b"], rnd, city)
    return g


def do_scores(w, res):
    for r in res:
        a, b = CODE.get(r["a"]), CODE.get(r["b"])
        if not a or not b or r["date"] < "2026-12-26": continue
        g = find_game(w["games"], r["date"], a, b)
        fin, when = None, None
        if g is None or not is_final(g):
            try: fin, when = read_game(page(r["href"]), r["date"])
            except Exception as e: print("game page not read:", r["href"], str(e)[:80])
        if g is None:
            if not when: print("playoff game without a start time yet:", r["href"]); continue
            g = add_playoff(w, r, when)
        sa, sb = (r["sa"], r["sb"]) if g["a"] == a else (r["sb"], r["sa"])
        age = (NOW - utc(g["utc"])).total_seconds() / 3600
        if age < 0: continue
        done = is_final(g) or (age >= 1.75 and (fin or (fin is None and age >= 4)))
        if done and sa == sb: print("tied final ignored:", r["href"]); continue
        g["sa"], g["sb"] = sa, sb
        if done:
            g["status"] = "FINAL"
            if r["ot"]: g["ot"] = r["ot"]
            else: g.pop("ot", None)


def find_playoffs(w, soup):
    for a in soup.find_all("a", href=GLINK):
        m = GLINK.search(a["href"]); r = {"date": m[2], "a": m[3], "b": m[4]}
        if m[2] < "2027-01-01" or r["a"] not in CODE or r["b"] not in CODE or find_game(w["games"], m[2], CODE[r["a"]], CODE[r["b"]]): continue
        try: _, when = read_game(page(m[0]), m[2])
        except Exception as e: print("game page not read:", m[0], str(e)[:80]); continue
        if when: add_playoff(w, r, when)


def do_standings(w):
    if not any(is_final(g) and g.get("group") for g in w["games"]): return
    st = {}
    for gr in w["groups"]:
        T = st[gr["name"]] = {c: {"gp": 0, "w": 0, "otw": 0, "otl": 0, "l": 0, "gf": 0, "ga": 0, "pts": 0} for c in gr["teams"]}
        for g in w["games"]:
            if not (is_final(g) and g.get("group") and g["a"] in T and g["b"] in T): continue
            for me, f, a in ((g["a"], g["sa"], g["sb"]), (g["b"], g["sb"], g["sa"])):
                t = T[me]; t["gp"] += 1; t["gf"] += f; t["ga"] += a
                k = ("otw" if f > a else "otl") if g.get("ot") else ("w" if f > a else "l")
                t[k] += 1; t["pts"] += {"w": 3, "otw": 2, "otl": 1, "l": 0}[k]
    w["standings"] = st


def line(p, base, opp):
    g, a = p["g"] - base[1], p["a"] - base[2]
    if g < 0 or a < 0: return ""
    return (" ".join(x for x in ("%dG" % g if g else "", "%dA" % a if a else "") if x) or "No points") + " vs " + opp


def do_players(w, code, sk):
    """Season totals come straight from the page. The last-game line is what changed since the game before."""
    mine = [p for p in w["players"] if p["c"] == code]
    played = sorted((g for g in w["games"] if code in (g["a"], g["b"]) and utc(g["utc"]) <= NOW), key=lambda g: g["utc"])
    tgp = max([v[0] for v in sk.values()] or [0])          # how many of the team's games the page includes
    if tgp == 0: return
    if tgp > len(played): print(code, "page shows", tgp, "games but only", len(played), "have started - ignored"); return
    for p in mine:
        hit = [v for n, v in sk.items() if norm(n) == norm(p["name"])] or [v for n, v in sk.items() if norm(n).endswith(norm(p["name"].split()[-1]))]
        if len(hit) != 1: print("not found on the", code, "page:", p["name"]); continue
        gp, g, a = hit[0]; old = (p.get("gp") or 0, p.get("g") or 0, p.get("a") or 0)
        s = p.get("_last") or {"team": 0, "base": None, "opp": ""}
        if gp < old[0] or tgp < s["team"]: print(p["name"], "games went down - kept the old numbers"); continue
        p["gp"], p["g"], p["a"] = gp, g, a
        gm = played[tgp - 1]; opp = gm["b"] if gm["a"] == code else gm["a"]
        if gp > old[0]:
            one = gp - old[0] == 1 and tgp - s["team"] <= 1
            s = {"team": tgp, "base": list(old) if one else None, "opp": opp if one else ""}
        else: s["team"] = tgp                               # didn't dress, or a stat correction
        p["lastGame"] = line(p, s["base"], s["opp"]) if s["base"] else ""
        p["_last"] = s


def do_finals(w):
    po = [g for g in w["games"] if not g.get("group") and is_final(g)]
    n = {}
    for g in po:
        for c in (g["a"], g["b"]): n[c] = n.get(c, 0) + 1
    if sum(1 for c in n if n[c] == 3) != 4: return           # both medal games are done when four teams have played three playoff games
    pl, win = {}, lambda g: (g["a"], g["b"]) if g["sa"] > g["sb"] else (g["b"], g["a"])
    top = [c for c in n if n[c] == 3]; seq = sorted(po, key=lambda g: g["utc"])
    semi = [g for g in seq if g["a"] in top and g["b"] in top][:2]; sw = {win(g)[0] for g in semi}
    for g in [g for g in seq if g["a"] in top and g["b"] in top][2:]:
        x, y = win(g); gold = g["a"] in sw
        pl[x], pl[y] = ("GOLD", "SILVER") if gold else ("BRONZE", "4TH")
    for g in seq:
        x, y = win(g)
        if x in top: pl.setdefault(y, "QUARTERFINALS")
        elif y not in top: pl[x], pl[y] = "9TH", "10TH"
    order = ["GOLD", "SILVER", "BRONZE", "4TH", "QUARTERFINALS", "9TH", "10TH"]
    mine = {p["c"] for p in w["players"] if str(p.get("status", "")).upper() != "CUT"}
    w["finals"] = sorted(({"c": c, "place": pl[c]} for c in mine if c in pl), key=lambda f: order.index(f["place"]))


def path(code, season=None): return "/team/%d/%s-u20%s?tab=stats" % (TEAMS[code][0], TEAMS[code][1], "/" + season if season else "")


def self_test(w):
    """Before the first game: prove the pages can be read from GitHub, using last year's finished tournament."""
    last = read_scores(page("/league/wjc-20/scores/" + LAST))
    c = next((v for n, v in read_team(page(path("CAN", LAST)), LAST).items() if norm(n) == "braedencootes"), None)
    found = []
    for code in sorted({p["c"] for p in w["players"]}):
        names = [norm(n) for n in read_team(page(path(code)), SEASON)]
        found += [p["name"] for p in w["players"] if p["c"] == code and norm(p["name"]) in names]
    ok = len(last) == 29 and c == (7, 2, 0) and len(found) == len(w["players"])
    return "%s: last year %d of 29 games, Cootes %s (should be 7 GP 2 G 0 A), %d of %d players found" % (
        "READY" if ok else "PROBLEM", len(last), "%d GP %d G %d A" % c if c else "not found", len(found), len(w["players"]))


def main():
    w = json.load(open("wjc.json", encoding="utf-8")); before = json.dumps(w, ensure_ascii=False)
    first, auto = min(utc(g["utc"]) for g in w["games"]), w.get("_auto") or {}
    if NOW > utc(w["end"]) + datetime.timedelta(days=2): print("tournament is over"); return
    notes = []

    def step(name, fn):
        try: fn()
        except Exception as e: notes.append(name + " failed: " + str(e)[:120]); print(notes[-1])

    if NOW < first:
        if auto.get("msg", "").startswith("READY"): print("ready, waiting for the first game"); return
        try: msg = self_test(w)
        except Exception as e: msg = "PROBLEM: " + str(e)[:200]
    else:
        step("scores", lambda: do_scores(w, read_scores(page("/league/wjc-20/scores/" + SEASON))))
        if NOW > utc("2027-01-01T02:00:00Z") and not w.get("finals"): step("playoff games", lambda: find_playoffs(w, page("/league/wjc-20")))
        step("standings", lambda: do_standings(w))
        for code in sorted({p["c"] for p in w["players"]}):
            if any(code in (g["a"], g["b"]) and 0 <= (NOW - utc(g["utc"])).total_seconds() <= 40 * 3600 for g in w["games"]):
                step(code + " stats", lambda: do_players(w, code, read_team(page(path(code)), SEASON)))
        step("final results", lambda: do_finals(w))
        msg = "; ".join(notes) or "OK: %d games final" % sum(is_final(g) for g in w["games"])
    print(msg)
    if auto.get("msg") != msg or json.dumps(w, ensure_ascii=False) != before:
        w["_auto"] = {"msg": msg, "at": iso(NOW)}
        json.dump(w, open("wjc.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        print("wjc.json updated")


if __name__ == "__main__":
    main()
