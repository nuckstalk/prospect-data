"""World Juniors: fills in wjc.json by itself from Wikipedia's tournament page, read through Wikipedia's official API.
Scores (also during games), standings, playoff games, scorers, last game and final results. A player's "status" is never touched.
Optional: a file named wjc_results.txt with typed-in lines beats Wikipedia for those games (also the place to mark a player DNP).
If the page can't be read or a game looks wrong, the last good numbers stay. "_auto" in wjc.json says how the last run went."""
import datetime, html, json, os, re, unicodedata, urllib.request
from zoneinfo import ZoneInfo

UTC, PT = datetime.timezone.utc, ZoneInfo("America/Vancouver")
LOCAL = datetime.timezone(datetime.timedelta(hours=-6))   # Alberta time, as used on the Wikipedia page
NOW = datetime.datetime.now(UTC)
CODES = {"CAN", "CZE", "FIN", "GER", "LAT", "NOR", "SVK", "SWE", "SUI", "USA"}
# playoff start times (UTC) -> round, city
SLOTS = {"2027-01-02T16:00:00Z": ("Relegation", "Edmonton"), "2027-01-02T18:00:00Z": ("Quarterfinal", "Red Deer"),
         "2027-01-02T20:30:00Z": ("Quarterfinal", "Edmonton"), "2027-01-02T23:00:00Z": ("Quarterfinal", "Red Deer"),
         "2027-01-03T01:30:00Z": ("Quarterfinal", "Edmonton"), "2027-01-04T21:30:00Z": ("Semifinal", "Edmonton"),
         "2027-01-05T01:30:00Z": ("Semifinal", "Edmonton"), "2027-01-05T21:30:00Z": ("Bronze", "Edmonton"), "2027-01-06T01:30:00Z": ("Gold", "Edmonton")}


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", s)


def utc(s): return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))


def iso(d): return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_final(g): return str(g.get("status", "")).upper() == "FINAL"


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


def clock(d): d = d.astimezone(PT); return d.strftime("%b ") + str(d.day), d.strftime("%I:%M %p").lstrip("0")


def read_line(w, raw):
    """One line of the text file -> (game, {player: (g, a)})  or None if it isn't filled in yet"""
    parts = [x.strip() for x in raw.split("|")]
    if len(parts) < 2: raise ValueError("needs a | after the date")
    m = re.fullmatch(r"([A-Z?]{3})\s*(\d+|\?)\s*[-,]?\s*([A-Z?]{3})\s*(\d+|\?)\s*(OT|SO)?", parts[1].upper())
    if not m: raise ValueError("score should look like CAN 4 SUI 2")
    a, b = m[1], m[3]
    if "?" in a + b: return None
    if a not in CODES or b not in CODES or a == b: raise ValueError("team code not recognized")
    d = re.match(r"([A-Za-z]{3})\w*\s+(\d{1,2})(?:\s+(\d{1,2}:\d\d)\s*([AP]M))?", parts[0], re.I)
    if not d: raise ValueError("date not recognized")
    day = d[1].title() + " " + str(int(d[2]))
    if d[3]:
        at = d[3].lstrip("0") + " " + d[4].upper()
        s = next((s for s in SLOTS if clock(utc(s)) == (day, at)), None)
        if not s: raise ValueError("playoff time not recognized")
        g = {"date": utc(s).astimezone(PT).strftime("%Y-%m-%d"), "time": at, "utc": s, "a": a, "b": b, "group": "", "round": SLOTS[s][0],
             "city": SLOTS[s][1], "sa": None, "sb": None, "status": ""}
        w["games"].append(g)
    else:
        g = next((g for g in w["games"] if g.get("group") and {g["a"], g["b"]} == {a, b} and clock(utc(g["utc"]))[0] == day), None)
        if not g: raise ValueError("no such game that day")
    if "?" in (m[2], m[4]): return None
    sa, sb = int(m[2]), int(m[4])
    if sa == sb: raise ValueError("a final can't be tied")
    if m[5] and abs(sa - sb) != 1: raise ValueError("an OT or SO game is decided by one goal")
    if utc(g["utc"]) > NOW: raise ValueError("this game hasn't started yet")
    lines, bad = {}, []
    for x in parts[2:]:
        if not x or "?" in x: continue
        q = re.fullmatch(r"(.+?)\s+(?:(DNP)|(\d+)\s*G?[\s,-]+(\d+)\s*A?)", x, re.I)
        p = q and next((p for p in w["players"] if p["c"] in (a, b) and norm(p["name"]).endswith(norm(q[1]))), None)
        if not p: bad.append(x); continue
        if q[2]: continue
        gl, asst, tm = int(q[3]), int(q[4]), sa if p["c"] == a else sb
        if gl + asst > tm: bad.append(x + " (more points than team goals)"); continue
        lines[p["name"]] = (gl, asst, b if p["c"] == a else a)
    g["sa"], g["sb"] = (sa, sb) if g["a"] == a else (sb, sa)
    g["status"] = "FINAL"
    if m[5]: g["ot"] = m[5].upper()
    return g, lines, bad


# ---------------------------------------------------------------- Wikipedia
def wiki(year):
    url = ("https://en.wikipedia.org/w/api.php?action=query&prop=revisions&rvprop=content&rvslots=main&format=json&formatversion=2"
           "&titles=%d_World_Junior_Ice_Hockey_Championships" % year)
    rq = urllib.request.Request(url, headers={"User-Agent": "NucksTalk-WorldJuniors/1.0 (https://www.nuckstalk.com)"})
    with urllib.request.urlopen(rq, timeout=40) as r:
        return json.load(r)["query"]["pages"][0]["revisions"][0]["slots"]["main"]["content"]


def plain(s):
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S); s = re.sub(r"<ref[^>]*/>|<ref.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"\[\[[^\[\]|]*\|([^\[\]]*)\]\]", r"\1", s); s = re.sub(r"\[\[([^\[\]]*)\]\]", r"\1", s)
    s = re.sub(r"\{\{(?:small|nowrap|abbr)\|([^{}|]*)[^{}]*\}\}", r"\1", s, flags=re.I)
    s = re.sub(r"<br\s*/?>", " / ", s, flags=re.I); s = re.sub(r"<[^>]+>|\{\{[^{}]*\}\}", "", s)
    return re.sub("[\u2010-\u2015\u2212]", "-", html.unescape(s)).replace("'''", "").strip()


TAG = re.compile(r"(?:PP|SH|EA|EN|ENG|PS|GWG|GWS|OT|SO|ES|EQ|PPG|SHG|unassisted)\d?", re.I)


def goals(s):
    """'Hage (McKenna, Parekh) (PP) - 60:44 / ...' -> [(scorer, [assists])]"""
    out = []
    for x in re.split(r"\s/\s|\s/|/\s", plain(s)):
        x = re.sub(r"^\s*\d{1,3}:\d\d\s*-?\s*|\s*-?\s*\d{1,3}:\d\d\s*$", "", x).strip()
        who = x.split("(")[0].strip(" -")
        if not re.search(r"[^\W\d_]", who): continue
        out.append((who, [t.strip() for p in re.findall(r"\(([^()]*)\)", x) for t in p.split(",") if t.strip() and not TAG.fullmatch(t.strip())]))
    return out


def boxes(text):
    """Every filled-in game box on the page"""
    out = []
    for b in re.findall(r"\{\{\s*Ice hockey box\b(.*?)\n\}\}", text, flags=re.S | re.I):
        f = {k.lower(): v.strip() for k, v in re.findall(r"\n\s*\|\s*(\w+)[ \t]*=(.*?)(?=\n\s*\||\Z)", b, flags=re.S)}
        t = [re.search(r"\{\{[^{}|]*\|\s*([A-Z]{3})\b", f.get(k, "")) for k in ("team1", "team2")]
        d = re.search(r"([A-Z][a-z]+) (\d{1,2}), (\d{4})", plain(f.get("date", "")))
        c = re.search(r"(\d{1,2}):(\d\d)\s*([ap])", plain(f.get("time", "")), re.I)
        if not all(t) or not d or not c: continue
        when = datetime.datetime.strptime(" ".join(d.groups()), "%B %d %Y").replace(
            hour=int(c[1]) % 12 + (12 if c[3].lower() == "p" else 0), minute=int(c[2]), tzinfo=LOCAL)
        sc = plain(f.get("score", "")); s = re.match(r"(\d{1,2})\s*-\s*(\d{1,2})", sc)
        x = {"when": when, "a": t[0][1], "b": t[1][1], "sa": None, "sb": None, "ot": "", "bold": "", "goals": [[], []], "full": False}
        if s:
            x["sa"], x["sb"] = int(s[1]), int(s[2])
            x["ot"] = "SO" if re.search(r"GWS|\bSO\b|shootout", sc, re.I) else "OT" if re.search(r"\bOT\b|overtime", sc, re.I) else ""
            x["bold"] = "".join(x[k] for k, n in (("a", "team1"), ("b", "team2")) if "'''" in f[n])
            x["goals"] = [goals(f.get("goals1", "")), goals(f.get("goals2", ""))]
            n = (len(x["goals"][0]), len(x["goals"][1])); e = (x["sa"], x["sb"])
            x["full"] = n == e
            if x["ot"] == "SO" and not x["full"]:             # the shootout winner isn't a scored goal
                x["full"] = n == ((e[0] - 1, e[1]) if e[0] > e[1] else (e[0], e[1] - 1))
        out.append(x)
    return out


def same(token, name):
    """Is 'Cootes' or 'B. Cootes' this player?"""
    first, last, t = norm(name.split()[0]), norm(name.split()[-1]), norm(token)
    return t.endswith(last) and first.startswith(t[:-len(last)])


def points(x, name, side):
    gs = x["goals"][side]
    return [sum(same(who, name) for who, _ in gs), sum(any(same(t, name) for t in a) for _, a in gs)]


def from_wiki(w, notes):
    for x in boxes(wiki(2027)):
        if x["a"] not in CODES or x["b"] not in CODES: continue
        day = x["when"].strftime("%Y-%m-%d")
        g = next((g for g in w["games"] if {g["a"], g["b"]} == {x["a"], x["b"]} and abs((utc(g["utc"]) - x["when"]).total_seconds()) < 20 * 3600), None)
        if g is None:
            if day < "2027-01-01": notes.append("unknown game on the page: " + x["a"] + "-" + x["b"] + " " + day); continue
            s = min(SLOTS, key=lambda s: abs((utc(s) - x["when"]).total_seconds())); rnd, city = SLOTS[s]
            if abs((utc(s) - x["when"]).total_seconds()) > 5400: notes.append("odd playoff time: " + x["a"] + "-" + x["b"]); continue
            # one game per time slot: if the page corrected a matchup, the old one goes
            w["games"] = [g for g in w["games"] if g.get("group") or g["utc"] != s]
            g = {"date": utc(s).astimezone(PT).strftime("%Y-%m-%d"), "time": clock(utc(s))[1], "utc": s, "a": x["a"], "b": x["b"], "group": "",
                 "round": rnd, "city": city, "sa": None, "sb": None, "status": ""}
            w["games"].append(g)
        age = (NOW - utc(g["utc"])).total_seconds() / 3600
        if x["sa"] is None or age < 0: continue
        sa, sb = (x["sa"], x["sb"]) if g["a"] == x["a"] else (x["sb"], x["sa"])
        lead = g["a"] if sa > sb else g["b"]
        done = sa != sb and ((age >= 1.9 and x["bold"] == lead) or age >= 4)     # the winner is put in bold once a game ends
        if is_final(g) and not done: continue
        g["sa"], g["sb"] = sa, sb
        if not done: continue
        g["status"] = "FINAL"; g.pop("ot", None)
        if x["ot"]: g["ot"] = x["ot"]
        # points count once every goal on the scoreboard has a scorer listed (after half a day, take what is there)
        if x["full"] or (age >= 12 and any(x["goals"])):
            if not x["full"]: notes.append("scorers don't match the score: " + g["a"] + "-" + g["b"] + " " + g["date"])
            g["pts"] = {p["name"]: points(x, p["name"], 0 if x["a"] == p["c"] else 1) for p in w["players"] if p["c"] in (x["a"], x["b"])}


def from_file(w, notes):
    """Typed-in lines win over Wikipedia"""
    if not os.path.exists("wjc_results.txt"): return
    for raw in open("wjc_results.txt", encoding="utf-8-sig"):
        raw = raw.strip()
        if not raw or raw.startswith("#"): continue
        t = {"games": [json.loads(json.dumps(g)) for g in w["games"] if g.get("group")], "players": w["players"]}
        try: r = read_line(t, raw)
        except Exception as e: notes.append("SKIPPED [" + raw[:45] + "]: " + str(e)[:80]); continue
        if not r: continue
        g, lines, bad = r; notes += ["SKIPPED PLAYER [" + x + "] on " + raw[:22] for x in bad]
        old = next((x for x in w["games"] if x["utc"] == g["utc"]), {})
        typed = {p["name"] for p in w["players"] for x in raw.split("|")[2:] if "?" not in x and x.strip() not in bad and norm(p["name"].split()[-1]) in norm(x)}
        g["pts"] = {k: v for k, v in (old.get("pts") or {}).items() if k not in typed}
        for n in typed: g["pts"][n] = list(lines[n][:2]) if n in lines else None      # None = did not play
        w["games"] = [x for x in w["games"] if x["utc"] != g["utc"]] + [g]


def totals(w):
    for p in w["players"]:
        mine = [(g["pts"][p["name"]], g["b"] if g["a"] == p["c"] else g["a"]) for g in w["games"] if is_final(g) and (g.get("pts") or {}).get(p["name"])]
        p["gp"], p["g"], p["a"] = (len(mine), sum(x[0][0] for x in mine), sum(x[0][1] for x in mine)) if mine else (None, None, None)
        p["lastGame"] = ""
        if mine:
            (g, a), opp = mine[-1]
            p["lastGame"] = (" ".join(x for x in ("%dG" % g if g else "", "%dA" % a if a else "") if x) or "No points") + " vs " + opp


def self_test(w):
    """Before the first game: read last year's finished tournament and find this year's schedule"""
    last = boxes(wiki(2026)); full = sum(x["full"] for x in last); c = [0, 0]
    for x in last:
        if "CAN" in (x["a"], x["b"]): c = [i + j for i, j in zip(c, points(x, "Braeden Cootes", 0 if x["a"] == "CAN" else 1))]
    now = [x for x in boxes(wiki(2027)) if any({g["a"], g["b"]} == {x["a"], x["b"]} and utc(g["utc"]) == x["when"] for g in w["games"])]
    ok = len(last) == 29 and full >= 26 and c == [2, 0] and len(now) == 20
    return "%s: last year %d of 29 games, %d with every scorer, Cootes %dG %dA (should be 2G 0A); this year %d of 20 games found" % (
        "READY" if ok else "PROBLEM", len(last), full, c[0], c[1], len(now))


def main():
    w = json.load(open("wjc.json", encoding="utf-8")); old = w.pop("_auto", None) or {}; before = json.dumps(w, ensure_ascii=False)
    if NOW > utc(w["end"]) + datetime.timedelta(days=5): print("tournament is over"); return
    notes = []
    if NOW < min(utc(g["utc"]) for g in w["games"]):
        if old.get("msg", "").startswith("READY"): print("ready, waiting for the first game"); return
        try: msg = self_test(w)
        except Exception as e: msg = "PROBLEM: " + str(e)[:200]
    else:
        good = json.dumps(w)
        try: from_wiki(w, notes)
        except Exception as e: w = json.loads(good); notes = ["Wikipedia not read: " + str(e)[:120]]
        from_file(w, notes)
        w["games"].sort(key=lambda g: g["utc"]); totals(w); w["standings"] = w["finals"] = None; do_standings(w); do_finals(w)
        msg = "; ".join(notes) or "OK: %d games final" % sum(is_final(g) for g in w["games"])
    print(msg)
    if json.dumps(w, ensure_ascii=False) != before or old.get("msg") != msg:
        w["_auto"] = {"msg": msg, "at": iso(NOW)}
        json.dump(w, open("wjc.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False); print("wjc.json updated")


if __name__ == "__main__":
    main()
