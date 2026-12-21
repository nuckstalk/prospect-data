"""Compare tab analytics: advanced stats for every Canucks skater, with NHL percentiles.
Writes analytics.json. Leaves the file alone if anything looks wrong.

Sources
  NHL stats API (api.nhle.com): shot share (CF%, FF%), usage, zone starts, rates
  NHL EDGE (api-web.nhle.com): top skating speed and hardest shot, with the NHL's own percentiles
  MoneyPuck.com (only when USE_MONEYPUCK is True): expected goals (xGF%, ixG, goals vs expected)
    MoneyPuck data is free for non-commercial use, and MoneyPuck.com must be credited.
"""
import csv, io, json, sys, datetime, urllib.request

USE_MONEYPUCK = True       # MoneyPuck.com expected goals (free for non-commercial use, credit MoneyPuck.com)
MP_HOURS = 6               # download MoneyPuck at most every 6 hours (they update once a day)
MIN_MINUTES = 200          # a player needs this many minutes to be in the percentile pool

H = {"User-Agent": "Mozilla/5.0"}
NOW = datetime.datetime.now(datetime.timezone.utc)


def fetch(url, raw=False):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=60).read()
        return r.decode("utf-8") if raw else json.loads(r)
    except Exception as e:
        print("FETCH FAILED:", url, "->", e)
        return None


def num(v):
    try:
        return float(v) if v is not None and v != "" else None
    except Exception:
        return None


def grp(pos):
    return "D" if str(pos).upper().startswith("D") else "F"


# ---- which players: every Canucks skater in stats.json
try:
    stats = json.load(open("stats.json", encoding="utf-8"))
except Exception as e:
    print("no stats.json:", e); sys.exit(0)
season = str(stats.get("season", ""))
van = {p["id"]: p for p in stats.get("skaters", []) if p.get("id") and p.get("pos") != "G"}
if not season or not van:
    print("no season / skaters - leaving analytics.json alone"); sys.exit(0)
print("season", season, "| Canucks skaters", len(van))


# ---- NHL stats API reports (whole league, regular season)
def report(name):
    # the NHL sends at most 100 rows at a time, so page through with start=
    rows, start, total = [], 0, None
    while start < 3000:
        url = ("https://api.nhle.com/stats/rest/en/skater/%s?start=%d&limit=100&sort=playerId"
               "&cayenneExp=seasonId=%s%%20and%%20gameTypeId=2" % (name, start, season))
        d = fetch(url)
        if not d:
            break
        chunk = d.get("data") or []
        total = d.get("total", total)
        rows += chunk
        start += 100
        if not chunk or (total is not None and start >= total):
            break
    print("report", name, "rows", len(rows), "of", total)
    return {r.get("playerId"): r for r in rows if r.get("playerId")}

summ = report("summary")
NHL_OK = len(summ) >= 300
if NHL_OK:
    perc = report("percentages")
    tois = report("timeonice")
    rate = report("scoringRates")
else:
    # the NHL stats API has been refusing this season since Dec 17, 2026.
    # MoneyPuck carries the same numbers, so they get built from MoneyPuck below.
    print("NHL stats API down - building the base stats from MoneyPuck instead")
    summ, perc, tois, rate = {}, {}, {}, {}
MPT = {}    # MoneyPuck: pid -> [total seconds, position]


def total_toi(pid):
    if not NHL_OK:
        return (MPT.get(pid) or [None])[0]
    t = num((tois.get(pid) or {}).get("timeOnIce"))
    if t is None:
        s = summ.get(pid) or {}
        a, g = num(s.get("timeOnIcePerGame")), num(s.get("gamesPlayed"))
        t = a * g if a is not None and g is not None else None
    return t


# every metric: value for each NHL skater -> {pid: value}
M = {}

def put(key, pid, v):
    if v is not None:
        M.setdefault(key, {})[pid] = v

for pid, s in summ.items():
    t = total_toi(pid)
    pts = num(s.get("points"))
    if t and pts is not None and t > 0:
        put("p60", pid, round(pts * 3600.0 / t, 2))
    gl, shots = num(s.get("goals")), num(s.get("shots"))
    if t and t > 0 and gl is not None:
        put("g60", pid, round(gl * 3600.0 / t, 2))
    if t and t > 0 and shots is not None:
        put("s60", pid, round(shots * 3600.0 / t, 2))
    sh = num(s.get("shootingPct"))
    if sh is not None and num(s.get("shots")):
        put("shp", pid, round(sh * 100, 1))
    a = num(s.get("timeOnIcePerGame"))
    if a is not None:
        put("toi", pid, round(a))
for pid, r in perc.items():
    for key, field, scale in (("cf", "satPercentage", 100), ("ff", "usatPercentage", 100),
                              ("cfr", "satRelative", 100), ("ffr", "usatRelative", 100), ("ozs", "zoneStartPct5v5", 100)):
        v = num(r.get(field))
        if v is not None:
            put(key, pid, round(v * scale, 1))
for pid, r in tois.items():
    for key, field in (("pptoi", "ppTimeOnIcePerGame"), ("shtoi", "shTimeOnIcePerGame")):
        v = num(r.get(field))
        if v is not None:
            put(key, pid, round(v))
for pid, r in rate.items():
    v = num(r.get("pointsPer605v5"))
    if v is not None:
        put("p605", pid, round(v, 2))


try:
    prev = json.load(open("analytics.json", encoding="utf-8"))
except Exception:
    prev = {}
prev_p = prev.get("p", {})

# ---- MoneyPuck expected goals (only if switched on)
MP_KEYS = ("xgf", "xgf60", "xga60", "ixg", "gax")
mp_ok = False
mp_at = prev.get("mpAt")
mp_reuse = False
if not NHL_OK and not USE_MONEYPUCK:
    print("NHL stats down and MoneyPuck off - leaving analytics.json alone"); sys.exit(0)
if not NHL_OK and prev.get("src") != "mp":
    mp_at = None    # the file still holds the broken NHL numbers: download MoneyPuck now
if USE_MONEYPUCK and prev.get("mp") and mp_at:
    try:
        age = (NOW - datetime.datetime.strptime(mp_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)).total_seconds()
        mp_reuse = age < MP_HOURS * 3600
    except Exception:
        mp_reuse = False
if mp_reuse and not NHL_OK:
    print("NHL stats down and MoneyPuck checked less than", MP_HOURS, "hours ago - leaving analytics.json alone"); sys.exit(0)
if mp_reuse:
    print("MoneyPuck: using values from", mp_at, "(downloaded less than", MP_HOURS, "hours ago)")
    mp_ok = True
elif USE_MONEYPUCK:
    txt = fetch("https://moneypuck.com/moneypuck/playerData/seasonSummary/%s/regular/skaters.csv" % season[:4], raw=True)
    if txt:
        rows = list(csv.DictReader(io.StringIO(txt)))
        by = {}
        for r in rows:
            try:
                by.setdefault(int(r.get("playerId")), {})[r.get("situation")] = r
            except Exception:
                pass
        if not NHL_OK:
            for pid, sit in by.items():
                al, ev, pp, pk = sit.get("all"), sit.get("5on5"), sit.get("5on4"), sit.get("4on5")
                if not al:
                    continue
                t, gp = num(al.get("icetime")), num(al.get("games_played"))
                if not t or not gp:
                    continue
                MPT[pid] = [t, al.get("position") or ""]
                pts, gl, sog = num(al.get("I_F_points")), num(al.get("I_F_goals")), num(al.get("I_F_shotsOnGoal"))
                if pts is not None:
                    put("p60", pid, round(pts * 3600.0 / t, 2))
                if gl is not None:
                    put("g60", pid, round(gl * 3600.0 / t, 2))
                if sog is not None:
                    put("s60", pid, round(sog * 3600.0 / t, 2))
                if gl is not None and sog:
                    put("shp", pid, round(gl * 100.0 / sog, 1))
                put("toi", pid, round(t / gp))
                for key, sx in (("pptoi", pp), ("shtoi", pk)):
                    put(key, pid, round((num((sx or {}).get("icetime")) or 0) / gp))
                if ev:
                    for key, on, off in (("cf", "onIce_corsiPercentage", "offIce_corsiPercentage"),
                                         ("ff", "onIce_fenwickPercentage", "offIce_fenwickPercentage")):
                        a, b = num(ev.get(on)), num(ev.get(off))
                        if a is not None:
                            put(key, pid, round(a * 100, 1))
                            if b is not None:
                                put(key + "r", pid, round((a - b) * 100, 1))
                    oz, dz = num(ev.get("I_F_oZoneShiftStarts")), num(ev.get("I_F_dZoneShiftStarts"))
                    if oz is not None and dz is not None and oz + dz > 0:
                        put("ozs", pid, round(oz * 100.0 / (oz + dz), 1))
                    et, ep = num(ev.get("icetime")), num(ev.get("I_F_points"))
                    if et and ep is not None:
                        put("p605", pid, round(ep * 3600.0 / et, 2))
            print("MoneyPuck base stats for", len(MPT), "players")
        for pid, sit in by.items():
            ev, al = sit.get("5on5"), sit.get("all")
            if ev:
                t = num(ev.get("icetime"))
                x = num(ev.get("onIce_xGoalsPercentage"))
                if x is not None:
                    put("xgf", pid, round(x * 100, 1))
                f, a = num(ev.get("OnIce_F_xGoals")), num(ev.get("OnIce_A_xGoals"))
                if t and t > 0 and f is not None:
                    put("xgf60", pid, round(f * 3600.0 / t, 2))
                if t and t > 0 and a is not None:
                    put("xga60", pid, round(a * 3600.0 / t, 2))
            if al:
                x, g = num(al.get("I_F_xGoals")), num(al.get("I_F_goals"))
                if x is not None:
                    put("ixg", pid, round(x, 1))
                if x is not None and g is not None:
                    put("gax", pid, round(g - x, 1))
        mp_ok = any(p in M.get("xgf", {}) for p in van)
        if mp_ok:
            mp_at = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
        print("MoneyPuck players", len(by), "| Canucks matched", sum(1 for p in van if p in M.get("xgf", {})))


if not NHL_OK and len(MPT) < 300:
    print("no NHL stats and no MoneyPuck base stats - leaving analytics.json alone"); sys.exit(0)

# ---- percentiles: vs NHL forwards or NHL defence with MIN_MINUTES+
LOWER_BETTER = {"xga60"}
pool = {}
for pid in (summ if NHL_OK else MPT):
    t = total_toi(pid)
    pos = (summ.get(pid) or {}).get("positionCode") if NHL_OK else MPT[pid][1]
    if t and t >= MIN_MINUTES * 60:
        pool.setdefault(grp(pos), []).append(pid)
print("percentile pool: F", len(pool.get("F", [])), "| D", len(pool.get("D", [])))


def pctile(key, pid, g):
    vals = [M[key][x] for x in pool.get(g, []) if x in M.get(key, {})]
    v = M.get(key, {}).get(pid)
    if v is None or len(vals) < 20:
        return None
    lo = sum(1 for x in vals if x < v)
    eq = sum(1 for x in vals if x == v)
    p = int(round(100.0 * (lo + 0.5 * eq) / len(vals)))
    if key in LOWER_BETTER:
        p = 100 - p
    return max(1, min(99, p))


# ---- NHL EDGE: top speed + hardest shot for each Canucks skater (keeps last good values on a failure)

out = {}
edge_ok = 0
for pid, p in van.items():
    s = summ.get(pid) or {}
    g = grp(s.get("positionCode") or (MPT.get(pid) or [0, ""])[1] or p.get("pos"))
    t = total_toi(pid)
    q = bool(t and t >= MIN_MINUTES * 60)
    v = {}
    for key in ("p60", "p605", "g60", "s60", "cf", "ff", "cfr", "ffr", "xgf", "xgf60", "xga60", "ixg", "gax", "shp", "toi", "pptoi", "shtoi", "ozs"):
        if pid in M.get(key, {}):
            v[key] = [M[key][pid], pctile(key, pid, g) if q else None]
    if mp_reuse:
        old_v = (prev_p.get(str(pid)) or {}).get("v", {})
        for key in MP_KEYS:
            if key in old_v:
                v[key] = old_v[key]
    e = fetch("https://api-web.nhle.com/v1/edge/skater-detail/%s/%s/2" % (pid, season))
    if e:
        sp = ((e.get("skatingSpeed") or {}).get("speedMax") or {})
        sh = e.get("topShotSpeed") or {}
        if num(sp.get("metric")):
            v["spd"] = [round(num(sp["metric"]), 1), int(round(num(sp.get("percentile")) * 100)) if num(sp.get("percentile")) is not None else None]
        if num(sh.get("metric")):
            v["shot"] = [round(num(sh["metric"]), 1), int(round(num(sh.get("percentile")) * 100)) if num(sh.get("percentile")) is not None else None]
        edge_ok += 1
    else:
        old = (prev_p.get(str(pid)) or {}).get("v", {})
        for key in ("spd", "shot"):
            if key in old:
                v[key] = old[key]
    out[str(pid)] = {"g": g, "q": q, "min": int(t / 60) if t else 0, "v": v}
print("EDGE fetched for", edge_ok, "of", len(van))

data = {"season": season, "mp": mp_ok, "minMin": MIN_MINUTES, "p": out, "src": "nhl" if NHL_OK else "mp"}
if mp_ok and mp_at:
    data["mpAt"] = mp_at
if {k: v for k, v in prev.items() if k != "updated"} == data:
    print("no changes"); sys.exit(0)
data["updated"] = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
json.dump(data, open("analytics.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
print("analytics.json updated:", len(out), "players | MoneyPuck", mp_ok)
if out:
    k = next(iter(out)); print("sample:", k, out[k])
