"""Copies the team logos the site already uses into logos/, so the leaderboard can draw them into the game day story.
To change one, edit its file name here and run the "Copy team logos" workflow."""
import os, sys, urllib.request

LOGOS = {
    "ANA": "ANA_19961997-20052006_light",
    "BOS": "BOS_19551956-19941995_dark",
    "BUF": "BUF_19961997-19981999_dark",
    "CAR": "CAR_19971998-19981999_dark",
    "CBJ": "CBJ_dark",
    "CGY": "CGY_19801981-19931994_dark",
    "CHI": "CHI_19891990-19951996_dark",
    "COL": "COL_19951996-19981999_dark",
    "DAL": "DAL_19931994_dark",
    "DET": "DET_dark",
    "EDM": "EDM_19861987-19951996_dark",
    "FLA": "FLA_19931994-19981999_dark",
    "LAK": "LAK_19881989-19971998_dark",
    "MIN": "MIN_dark",
    "MTL": "MTL_19561957-19981999_dark",
    "NJD": "NJD_19921993-19981999_dark",
    "NSH": "NSH_19981999-20102011_dark",
    "NYI": "NYI_19721973-19941995_dark",
    "NYR": "NYR_19781979-19981999_dark",
    "OTT": "OTT_19921993-19961997_dark",
    "PHI": "PHI_19671968-19981999_dark",
    "PIT": "PIT_19921993-19981999_dark",
    "SEA": "SEA_dark",
    "SJS": "SJS_19911992-19971998_dark",
    "STL": "STL_19891990-19971998_dark",
    "TBL": "TBL_19921993-20002001_dark",
    "TOR": "TOR_19871988-20152016_dark",
    "UTA": "UTA_dark",
    "VGK": "VGK_dark",
    "WPG": "WIN_19901991-19951996_dark",
    "WSH": "WSH_19741975-19941995_dark",
}

os.makedirs("logos", exist_ok=True)
bad = []
for team, name in LOGOS.items():
    url = "https://assets.nhle.com/logos/nhl/svg/" + name + ".svg"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = urllib.request.urlopen(req, timeout=30).read()
        if b"<svg" not in data:
            raise ValueError("not an svg")
        with open("logos/" + team + ".svg", "wb") as f:
            f.write(data)
        print("ok", team, len(data))
    except Exception as e:
        bad.append(team)
        print("FAILED", team, e)
print("missing:", bad or "none")
if len(bad) == len(LOGOS):
    sys.exit(1)
