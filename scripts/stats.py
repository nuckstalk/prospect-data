"""Canucks Stats Hub: pull skater, goalie, standings and team stats from the NHL's public API
and write stats.json. Leaves the file alone if anything looks wrong."""
import json, re, sys, datetime, urllib.request

H = {"User-Agent": "Mozilla/5.0"}
NOW = datetime.datetime.now(datetime.timezone.utc)

def get(url):
    try:
        return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=30))
    except Exception as e:
        print("FETCH FAILED:", url, "->", e); return None

def nm(x):
    return (x.get("default") if isinstance(x, dict) else x) or ""

def num(v, d=0):
    try: return float(v) if v is not None else d
    except Exception: return d

def toi(sec):
    s = int(num(sec)); return "%d:%02d" % (s // 60, s % 60)

def pct(v):
    v = num(v)
    return round(v * 100 if v <= 1 else v, 1)

# ---- skaters + goalies
cs = get("https://api-web.nhle.com/v1/club-stats/VAN/now")
if not cs or not cs.get("skaters"):
    print("no club stats - leaving stats.json alone"); sys.exit(0)
season = str(cs.get("season", ""))
print("season:", season, "| skaters:", len(cs["skaters"]), "| goalies:", len(cs.get("goalies", [])))
print("first skater keys:", sorted(cs["skaters"][0].keys()))

skaters = []
for p in cs["skaters"]:
    gp = int(num(p.get("gamesPlayed")))
    skaters.append({
        "name": (nm(p.get("firstName")) + " " + nm(p.get("lastName"))).strip(), "id": p.get("playerId"),
        "pos": p.get("positionCode", ""), "gp": gp,
        "g": int(num(p.get("goals"))), "a": int(num(p.get("assists"))), "pts": int(num(p.get("points"))),
        "pm": int(num(p.get("plusMinus"))), "pim": int(num(p.get("penaltyMinutes"))),
        "ppg": int(num(p.get("powerPlayGoals"))), "sog": int(num(p.get("shots"))),
        "shg": int(num(p.get("shorthandedGoals"))), "gwg": int(num(p.get("gameWinningGoals"))),
        "otg": int(num(p.get("overtimeGoals"))), "shp": pct(p.get("shootingPctg")),
        "toi": toi(p.get("avgTimeOnIcePerGame")), "fo": pct(p.get("faceoffWinPctg")),
        "img": p.get("headshot", "")})
skaters.sort(key=lambda s: (-s["pts"], -s["g"], s["name"]))

goalies = []
for p in cs.get("goalies", []):
    goalies.append({
        "name": (nm(p.get("firstName")) + " " + nm(p.get("lastName"))).strip(), "id": p.get("playerId"),
        "gp": int(num(p.get("gamesPlayed"))), "gs": int(num(p.get("gamesStarted"))),
        "w": int(num(p.get("wins"))), "l": int(num(p.get("losses"))), "otl": int(num(p.get("overtimeLosses"))),
        "gaa": round(num(p.get("goalsAgainstAverage")), 2),
        "svp": ("%.3f" % num(p.get("savePercentage"))).lstrip("0"),
        "so": int(num(p.get("shutouts"))), "sa": int(num(p.get("shotsAgainst"))),
        "sv": int(num(p.get("saves"))), "ga": int(num(p.get("goalsAgainst"))), "img": p.get("headshot", "")})
goalies.sort(key=lambda g: (-g["gp"], g["name"]))


# ---- game-by-game logs (newest first) for the Trends tab
try:
    prev = json.load(open("stats.json", encoding="utf-8"))
except Exception:
    prev = {}
prev_logs = {p.get("id"): p.get("log") for p in prev.get("skaters", []) + prev.get("goalies", []) if p.get("log")}

# ---- birth dates (for the Age column). Never lets a failure break the update.
def _bd(v):
    v = str(v or "")[:10]
    return v if re.match(r"^\d{4}-\d{2}-\d{2}$", v) else None

try:
    bds = {p.get("id"): p.get("bd") for p in prev.get("skaters", []) + prev.get("goalies", []) if p.get("bd")}
    ro = get("https://api-web.nhle.com/v1/roster/VAN/current") or {}
    for grp in ("forwards", "defensemen", "goalies"):
        for x in ro.get(grp, []):
            if x.get("id") and _bd(x.get("birthDate")): bds[x["id"]] = _bd(x["birthDate"])
    for p in skaters + goalies:
        if p.get("id") and p["id"] not in bds:        # traded / called-up players not on the roster list
            lp = get("https://api-web.nhle.com/v1/player/%s/landing" % p["id"]) or {}
            if _bd(lp.get("birthDate")): bds[p["id"]] = _bd(lp["birthDate"])
    for p in skaters + goalies:
        if bds.get(p.get("id")): p["bd"] = bds[p["id"]]
    print("birth dates:", sum(1 for p in skaters + goalies if p.get("bd")), "of", len(skaters) + len(goalies))
except Exception as e:
    print("birth dates skipped:", e)

# ---- career season-by-season (NHL player page). Never lets a failure break the update.
def _season(v):
    v = str(v or "")
    return v[:4] + "-" + v[6:8] if len(v) == 8 else v

def _mins(v):
    try:
        v = str(v or "")
        if ":" in v:
            a = v.split(":"); return round(int(a[0]) + int(a[1]) / 60.0, 1)
        return round(float(v), 1) if v else 0
    except Exception:
        return 0

def _career(lp, goalie):
    out = []
    for r in (lp or {}).get("seasonTotals", []):
        if r.get("gameTypeId", 2) != 2: continue            # regular season only
        if str(r.get("leagueAbbrev", "")).upper() != "NHL": continue   # NHL seasons only (Canucks tab)
        team = nm(r.get("teamName")) or str(r.get("leagueAbbrev", ""))
        if goalie:
            out.append([_season(r.get("season")), team, int(num(r.get("gamesPlayed"))), int(num(r.get("wins"))), int(num(r.get("losses"))),
                        int(num(r.get("otLosses"))), round(num(r.get("goalsAgainstAvg")), 2), ("%.3f" % num(r.get("savePctg"))).lstrip("0"),
                        int(num(r.get("goalsAgainst"))), int(num(r.get("shotsAgainst"))), _mins(r.get("timeOnIce"))])
        else:
            out.append([_season(r.get("season")), team, int(num(r.get("gamesPlayed"))), int(num(r.get("goals"))), int(num(r.get("assists"))), int(num(r.get("points")))])
    out.sort(key=lambda x: x[0])
    return out

try:
    prev_c = {p.get("id"): p.get("career") for p in prev.get("skaters", []) + prev.get("goalies", []) if p.get("career")}
    got = 0
    for grp, isg in ((skaters, False), (goalies, True)):
        for p in grp:
            lp = get("https://api-web.nhle.com/v1/player/%s/landing" % p["id"]) if p.get("id") else None
            rows = _career(lp, isg) if lp else None
            if rows: p["career"] = rows; got += 1
            elif prev_c.get(p.get("id")): p["career"] = prev_c[p["id"]]
            if lp and not p.get("bd") and _bd(lp.get("birthDate")): p["bd"] = _bd(lp["birthDate"])
    print("career rows fetched for", got, "of", len(skaters) + len(goalies))
except Exception as e:
    print("career skipped:", e)

def tsec(t):
    try:
        m, sec = str(t).split(":"); return int(m) * 60 + int(sec)
    except Exception:
        return 0

def get_log(pid):
    d = get("https://api-web.nhle.com/v1/player/%s/game-log/now" % pid)
    gl = (d or {}).get("gameLog")
    if gl is None: return None
    return sorted(gl, key=lambda g: g.get("gameDate", ""), reverse=True)  # newest first, whatever order the NHL sends

logged = 0
for p in skaters:
    gl = get_log(p["id"]) if p.get("id") else None
    if gl is None:
        p["log"] = prev_logs.get(p.get("id"), []); continue
    p["log"] = [[g.get("gameDate", ""), int(num(g.get("goals"))), int(num(g.get("assists"))), int(num(g.get("points"))),
                 int(num(g.get("plusMinus"))), int(num(g.get("pim"))), int(num(g.get("shots"))),
                 int(num(g.get("powerPlayPoints"))), tsec(g.get("toi"))] for g in gl[:90]]
    logged += 1
for p in goalies:
    gl = get_log(p["id"]) if p.get("id") else None
    if gl is None:
        p["log"] = prev_logs.get(p.get("id"), []); continue
    p["log"] = [[g.get("gameDate", ""), str(g.get("decision", "")), int(num(g.get("shotsAgainst"))), int(num(g.get("goalsAgainst"))),
                 tsec(g.get("toi")), int(num(g.get("shutouts"))), int(num(g.get("gamesStarted")))] for g in gl[:90]]
    logged += 1
print("game logs fetched:", logged, "of", len(skaters) + len(goalies))
if skaters and skaters[0].get("log"): print("sample log row:", skaters[0]["log"][0])

# ---- standings (all 32 teams, compact)
st = get("https://api-web.nhle.com/v1/standings/now")
standings = []
if st and st.get("standings"):
    for t in st["standings"]:
        standings.append({
            "abbr": nm(t.get("teamAbbrev")), "name": nm(t.get("teamName")), "nick": nm(t.get("teamCommonName")),
            "div": t.get("divisionName", t.get("divisionAbbrev", "")), "conf": t.get("conferenceName", t.get("conferenceAbbrev", "")),
            "gp": int(num(t.get("gamesPlayed"))), "w": int(num(t.get("wins"))), "l": int(num(t.get("losses"))),
            "otl": int(num(t.get("otLosses"))), "pts": int(num(t.get("points"))),
            "gf": int(num(t.get("goalFor"))), "ga": int(num(t.get("goalAgainst"))),
            "diff": int(num(t.get("goalDifferential"))),
            "l10": "%d-%d-%d" % (num(t.get("l10Wins")), num(t.get("l10Losses")), num(t.get("l10OtLosses"))),
            "strk": "%s%s" % (t.get("streakCode", ""), int(num(t.get("streakCount")))) if t.get("streakCode") else "",
            "dseq": int(num(t.get("divisionSequence"))), "cseq": int(num(t.get("conferenceSequence"))),
            "lseq": int(num(t.get("leagueSequence")))})
    print("standings teams:", len(standings))
else:
    standings = [dict(t) for t in prev.get("standings") or []]   # keep the last good standings
    print("no standings from the NHL - keeping the last good ones:", len(standings))

# ---- team stats with league rank
team = {}
if season:
    url = ("https://api.nhle.com/stats/rest/en/team/summary?cayenneExp=seasonId=%s%%20and%%20gameTypeId=2" % season)
    ts = get(url)
    rows = (ts or {}).get("data", [])
    if rows:
        print("team rows:", len(rows), "| keys:", sorted(rows[0].keys()))
        METRICS = [("gf", "goalsForPerGame", True), ("ga", "goalsAgainstPerGame", False),
                   ("pp", "powerPlayPct", True), ("pk", "penaltyKillPct", True),
                   ("sf", "shotsForPerGame", True), ("sa", "shotsAgainstPerGame", False),
                   ("fo", "faceoffWinPct", True), ("pt", "pointPct", True)]
        van = next((r for r in rows if "Vancouver" in str(r.get("teamFullName", ""))), None)
        if van:
            for key, field, high in METRICS:
                vals = [num(r.get(field)) for r in rows if r.get(field) is not None]
                if van.get(field) is None or not vals: continue
                v = num(van[field])
                rank = 1 + sum(1 for x in vals if (x > v if high else x < v))
                team[key] = {"v": (pct(v) if key in ("pp", "pk", "fo", "pt") else round(v, 2)), "rank": rank}
    else:
        print("no team rows")

    # every team's PP / PK / shots / faceoffs / points % on its standings row (for the home page matchup). Never breaks the update.
    try:
        import unicodedata
        def _k(x):
            return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", str(x)).encode("ascii", "ignore").decode().lower())
        by = {_k(r.get("teamFullName")): r for r in rows}
        hit = 0
        for t in standings:
            r = by.get(_k(t.get("name")))
            if not r: continue
            for key, field in (("pp", "powerPlayPct"), ("pk", "penaltyKillPct"), ("fo", "faceoffWinPct"), ("ptp", "pointPct")):
                if r.get(field) is not None: t[key] = pct(r[field])
            for key, field in (("sf", "shotsForPerGame"), ("sa", "shotsAgainstPerGame"), ("gfpg", "goalsForPerGame"), ("gapg", "goalsAgainstPerGame")):
                if r.get(field) is not None: t[key] = round(num(r[field]), 2)
            hit += 1
        print("team stats added to standings for", hit, "of", len(standings), "teams")
    except Exception as e:
        print("standings team stats skipped:", e)

# ---- backup for the home page matchup + team stats: used only when the NHL's league-wide team report sends nothing.
# Starts from the last good numbers, then refreshes the Canucks and their next 3 opponents from the NHL's own game pages.
TKEYS = ("pp", "pk", "fo", "ptp", "sf", "sa", "gfpg", "gapg")
if not team:
    try:
        good = prev
        if not good.get("team") or not any("pp" in t for t in good.get("standings") or []):
            good = get("https://raw.githubusercontent.com/nuckstalk/prospect-data/973dd46ed804ae4947088e9b3c8ccb2b18182c08/stats.json") or {}
        if str(good.get("season", "")) != season: good = {}      # never carry numbers into a new season
        last = {t.get("abbr"): t for t in good.get("standings") or []}
        for t in standings:
            for k in TKEYS:
                if k not in t and k in last.get(t["abbr"], {}): t[k] = last[t["abbr"]][k]
            if t.get("gp"): t["ptp"] = round(100.0 * t["pts"] / (2 * t["gp"]), 1)
        team = {k: dict(v) for k, v in (good.get("team") or {}).items()}
        row = {t["abbr"]: t for t in standings}
        if "VAN" in row and "ptp" in row["VAN"]:
            exact = lambda t: t["pts"] / (2.0 * t["gp"]) if t.get("gp") else 0
            team["pt"] = {"v": row["VAN"]["ptp"], "rank": 1 + sum(1 for t in standings if exact(t) > exact(row["VAN"]))}
        FIELDS = (("pp", "pp", "ppPctg", True), ("pk", "pk", "pkPctg", True), ("fo", "fo", "faceoffWinningPctg", True),
                  ("gfpg", "gf", "goalsForPerGamePlayed", False), ("gapg", "ga", "goalsAgainstPerGamePlayed", False))
        games = [g for g in (get("https://api-web.nhle.com/v1/club-schedule-season/VAN/now") or {}).get("games") or []
                 if g.get("gameType") == 2 and g.get("gameState") in ("FUT", "PRE") and g.get("gameScheduleState", "OK") == "OK"]
        games.sort(key=lambda g: g.get("startTimeUTC", ""))
        fresh = []
        for g in games[:3]:
            ss = (get("https://api-web.nhle.com/v1/gamecenter/%s/right-rail" % g["id"]) or {}).get("teamSeasonStats") or {}
            if str(ss.get("contextSeason", "")) != season or ss.get("contextLabel") != "regular_season": continue
            for side in ("awayTeam", "homeTeam"):
                ab, x = (g.get(side) or {}).get("abbrev"), ss.get(side) or {}
                if ab not in row: continue
                for sk, tk, field, is_pct in FIELDS:
                    if x.get(field) is None: continue
                    v = pct(x[field]) if is_pct else round(num(x[field]), 2)
                    row[ab][sk] = v
                    if ab == "VAN" and x.get(field + "Rank"): team[tk] = {"v": v, "rank": int(x[field + "Rank"])}
                fresh.append(ab)
        print("team stats backup used | refreshed from game pages:", sorted(set(fresh)))
    except Exception as e:
        print("team stats backup skipped:", e)

# ---- current NHL roster (for the Cap Tracker page: who is up with the Canucks right now, incl. injured players)
roster = None
try:
    _r = get("https://api-web.nhle.com/v1/roster/VAN/current")
    if _r and (_r.get("forwards") or _r.get("defensemen")):
        roster = []
        for grp, ps in (("F", _r.get("forwards", [])), ("D", _r.get("defensemen", [])), ("G", _r.get("goalies", []))):
            for p in ps:
                roster.append({"name": (nm(p.get("firstName")) + " " + nm(p.get("lastName"))).strip(), "id": p.get("id"), "pos": grp})
        print("roster:", len(roster), "players")
except Exception as e:
    print("roster skipped:", e)
if not roster:
    try: roster = json.load(open("stats.json", encoding="utf-8")).get("roster")   # keep the last good roster
    except Exception: roster = None

data = {"season": season, "skaters": skaters, "goalies": goalies, "standings": standings, "team": team}
if roster: data["roster"] = roster

try:
    old = json.load(open("stats.json", encoding="utf-8"))
except Exception:
    old = {}
if {k: v for k, v in old.items() if k != "updated"} == data:
    print("no changes"); sys.exit(0)
data["updated"] = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
json.dump(data, open("stats.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
print("stats.json updated:", len(skaters), "skaters,", len(goalies), "goalies,", len(standings), "teams,", len(team), "team stats")
