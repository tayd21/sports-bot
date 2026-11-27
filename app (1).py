"""
Daily Sports Opinion — standalone Streamlit app.

Standalone: all the analysis from bot.py is embedded here, so Streamlit
Cloud only needs this file + requirements.txt (streamlit, requests).
No API key needed — data comes from the ESPN public API.

Run locally:  streamlit run app.py
Deploy: upload app.py + requirements.txt to GitHub, then deploy on
Streamlit Cloud with main file app.py.

Analysis only — not betting advice. No bets are placed. 18+, gamble responsibly.
"""

import math
from datetime import date, timedelta

import requests
import streamlit as st

LEAGUES = {
    "NFL": {"path": "football/nfl", "label": "NFL", "home_adv": 4.0},
    "NBA": {"path": "basketball/nba", "label": "NBA", "home_adv": 3.5},
    "NHL": {"path": "hockey/nhl", "label": "NHL", "home_adv": 3.0},
    "MLB": {"path": "baseball/mlb", "label": "MLB", "home_adv": 3.0},
    "EPL": {"path": "soccer/eng.1", "label": "Premier League", "home_adv": 4.0},
    "NCAAF": {"path": "football/college-football", "label": "College Football", "home_adv": 4.0},
    "MLS": {"path": "soccer/usa.1", "label": "MLS", "home_adv": 4.0},
}

LEADER_PRIORITY = ["points", "goals", "assists", "rebounds", "passingYards",
                   "rushingYards", "receivingYards", "totalYards", "saves",
                   "hits", "homeRuns", "strikeouts"]

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                         "AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/120.0 Safari/537.36"}


def fetch_json(url, timeout=15):
    try:
        # ESPN blocks non-browser User-Agents (403), so use a browser one.
        r = requests.get(url, timeout=timeout, headers=HEADERS)
        if r.status_code != 200:
            return None
        return r.json()
    except Exception:
        return None


def parse_record(summary, slug=None):
    """'8-2' -> (8, 2, 0) wins, losses, draws.
    Soccer '2-3-6' is W-D-L. NHL '15-8-1' is W-L-OTL (OTL is a loss)."""
    if not summary:
        return (0, 0, 0)
    try:
        parts = [int(x) for x in str(summary).split("-")]
    except ValueError:
        return (0, 0, 0)
    if len(parts) == 2:
        return (parts[0], parts[1], 0)
    if len(parts) >= 3:
        if slug == "NHL":
            return (parts[0], parts[1] + parts[2], 0)
        return (parts[0], parts[2], parts[1])
    return (0, 0, 0)


def win_pct(record_summary, slug=None):
    w, l, d = parse_record(record_summary, slug)
    total = w + l + d
    if total == 0:
        return 0.5, w, l, d
    return (w + 0.5 * d) / total, w, l, d


def competitor_info(comp, slug=None):
    team = comp.get("team", {})
    records = {r.get("type"): r.get("summary") for r in comp.get("records", [])}
    overall = records.get("total") or records.get("overall") or ""
    pct, w, l, d = win_pct(overall, slug)
    return {
        "name": team.get("displayName", "?"),
        "abbr": team.get("abbreviation", "?"),
        "home_away": comp.get("homeAway", "?"),
        "record": overall,
        "win_pct": pct,
        "wins": w, "losses": l, "draws": d,
        "home_record": records.get("home", ""),
        "road_record": records.get("road", ""),
        "score": comp.get("score"),
        "winner": comp.get("winner"),
    }


def predict_game(home, away, home_adv=4.0):
    """Simple analytics model. Returns (pick_name, prob, confidence, reason)."""
    _, hw, hl, _ = win_pct(home["home_record"]) if home["home_record"] else (0, 0, 0, 0)
    _, aw, al, _ = win_pct(away["road_record"]) if away["road_record"] else (0, 0, 0, 0)
    home_split = (hw / (hw + hl)) if (hw + hl) else home["win_pct"]
    away_split = (aw / (aw + al)) if (aw + al) else away["win_pct"]
    home_rating = 0.6 * home["win_pct"] * 100 + 0.4 * home_split * 100 + home_adv
    away_rating = 0.6 * away["win_pct"] * 100 + 0.4 * away_split * 100
    diff = home_rating - away_rating
    prob_home = 1.0 / (1.0 + math.exp(-diff / 12.0))
    if prob_home >= 0.5:
        pick, prob = home["name"], prob_home
    else:
        pick, prob = away["name"], 1.0 - prob_home
    confidence = "High" if prob >= 0.65 else "Medium" if prob >= 0.57 else "Low"
    reason = (f"{home['name']} {home['record']} ({home['win_pct']:.0%} win) vs "
              f"{away['name']} {away['record']} ({away['win_pct']:.0%} win), "
              f"home advantage applied")
    return pick, prob, confidence, reason


def odds_info(comp):
    odds = comp.get("odds") or []
    if not odds:
        return None
    o = odds[0]
    provider = (o.get("provider") or {}).get("displayName", "ESPN")
    market_fav = None
    if o.get("awayTeamOdds", {}).get("favorite"):
        market_fav = o["awayTeamOdds"]["team"].get("displayName")
    elif o.get("homeTeamOdds", {}).get("favorite"):
        market_fav = o["homeTeamOdds"]["team"].get("displayName")
    return {
        "provider": provider,
        "details": o.get("details", ""),
        "over_under": o.get("overUnder"),
        "market_favorite": market_fav,
    }


def fetch_scoreboard(league_path, day):
    datestr = day.strftime("%Y%m%d")
    url = (f"https://site.api.espn.com/apis/site/v2/sports/{league_path}"
           f"/scoreboard?dates={datestr}")
    return fetch_json(url)


def fetch_summary(league_path, event_id):
    url = (f"https://site.api.espn.com/apis/site/v2/sports/{league_path}"
           f"/summary?event={event_id}")
    return fetch_json(url)


def game_leaders(summary):
    out = []
    for team_block in summary.get("leaders") or []:
        team = (team_block.get("team") or {}).get("displayName", "")
        for cat in team_block.get("leaders") or []:
            if cat.get("name") not in LEADER_PRIORITY:
                continue
            top = (cat.get("leaders") or [{}])[0]
            athlete = top.get("athlete") or {}
            name = athlete.get("displayName") or athlete.get("fullName") or "?"
            out.append(f"{name} ({team}) — {top.get('displayValue', '')} "
                       f"{cat.get('displayName', '')}")
    return out[:6]


@st.cache_data(ttl=3600, show_spinner=False)
def analyze_league(slug, today_iso):
    """Returns (upcoming_rows, result_rows) for one league, cached 1 hour."""
    league = LEAGUES[slug]
    path = league["path"]
    today = date.fromisoformat(today_iso)
    yesterday = today - timedelta(days=1)
    upcoming, results = [], []

    for day, label in [(today, "Today"), (today + timedelta(days=1), "Tomorrow")]:
        data = fetch_scoreboard(path, day)
        if not data:
            continue
        for ev in data.get("events") or []:
            state = (ev.get("status") or {}).get("type", {}).get("state", "")
            comp = (ev.get("competitions") or [{}])[0]
            comps = comp.get("competitors") or []
            if len(comps) < 2:
                continue
            home = competitor_info(next(c for c in comps if c.get("homeAway") == "home"), slug)
            away = competitor_info(next(c for c in comps if c.get("homeAway") == "away"), slug)
            when = (ev.get("status") or {}).get("type", {}).get("shortDetail", "") \
                or ev.get("date", "")[:16]
            if state == "pre":
                pick, prob, conf, reason = predict_game(home, away, league["home_adv"])
                odds = odds_info(comp)
                if odds:
                    odds_txt = f"{odds['details']} (O/U {odds['over_under']}) — {odds['provider']}"
                    lean = ("✅ Agrees" if odds["market_favorite"] == pick
                            else (f"⚠️ Market favours {odds['market_favorite']}"
                                  if odds["market_favorite"] else "—"))
                else:
                    odds_txt, lean = "No odds yet", "—"
                upcoming.append({
                    "Game": f"{label} {when}: {away['name']} ({away['record']}) @ "
                            f"{home['name']} ({home['record']})",
                    "Model pick": pick,
                    "Win prob.": f"{prob:.0%}",
                    "Confidence": conf,
                    "Odds": odds_txt,
                    "Model vs market": lean,
                    "_prob": prob, "_reason": reason, "_when": when,
                })
            elif state == "post":
                results.append((ev, home, away))

    if True:  # yesterday's results, for top player performances
        data = fetch_scoreboard(path, yesterday)
        if data:
            for ev in (data.get("events") or [])[:8]:
                if (ev.get("status") or {}).get("type", {}).get("state") != "post":
                    continue
                comp = (ev.get("competitions") or [{}])[0]
                comps = comp.get("competitors") or []
                if len(comps) < 2:
                    continue
                home = competitor_info(next(c for c in comps if c.get("homeAway") == "home"), slug)
                away = competitor_info(next(c for c in comps if c.get("homeAway") == "away"), slug)
                if all(r[0].get("id") != ev.get("id") for r in results):
                    results.append((ev, home, away))

    result_rows = []
    for ev, home, away in results[:5]:
        winner = ""
        if home.get("winner"):
            winner = f" — {home['name']} won"
        elif away.get("winner"):
            winner = f" — {away['name']} won"
        leaders = []
        summary = fetch_summary(path, ev.get("id"))
        if summary:
            leaders = game_leaders(summary)
        result_rows.append({
            "Result": f"{away['name']} {away['score']} @ {home['name']} {home['score']}{winner}",
            "Top players": "; ".join(leaders) if leaders else "—",
        })
    return upcoming, result_rows


@st.cache_data(ttl=3600, show_spinner=False)
def injuries_for_league(league_path, max_items=15):
    data = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/{league_path}/injuries")
    if not data:
        return []
    rows = []
    for team_block in data.get("injuries") or []:
        team = team_block.get("displayName", "")
        for inj in team_block.get("injuries") or []:
            athlete = inj.get("athlete") or {}
            rows.append({
                "Player": athlete.get("displayName", "?"),
                "Team": team,
                "Status": inj.get("status", ""),
                "Note": (inj.get("shortComment") or inj.get("longComment") or "")[:160],
            })
    priority = {"Out": 0, "Doubtful": 1, "Questionable": 2, "Day-To-Day": 3}
    rows.sort(key=lambda r: priority.get(r["Status"], 4))
    return rows[:max_items]


# ---- Streamlit UI ----

st.set_page_config(page_title="Daily Sports Opinion", page_icon="🏈", layout="wide")
st.title("🏈 Daily Sports Opinion")
st.caption("Analysis only — **not betting advice**. Predictions are a simple model "
           "(win % + home/road form + home advantage) compared with published odds. "
           "No bet is ever a sure thing. 18+, gamble responsibly. Data: ESPN public API, no key needed.")

today = date.today()
st.write(f"**{today.strftime('%A, %B %d, %Y')}** — today + tomorrow's games, plus yesterday's results.")

with st.sidebar:
    st.header("Leagues")
    chosen = st.multiselect("Pick leagues", list(LEAGUES.keys()),
                            default=["NFL", "NBA", "NHL", "MLB", "EPL"])
    show_injuries = st.checkbox("Show injury reports", value=True)
    if st.button("🔄 Refresh data"):
        st.cache_data.clear()
        st.rerun()

if not chosen:
    st.warning("Pick at least one league on the left.")
    st.stop()

with st.spinner("Fetching today's games from ESPN..."):
    all_upcoming = []
    league_data = {}
    for slug in chosen:
        upcoming, results = analyze_league(slug, today.isoformat())
        league_data[slug] = (upcoming, results)
        all_upcoming.extend([(slug, u) for u in upcoming])

# Top picks across all chosen leagues
if all_upcoming:
    st.subheader("⭐ Top picks today")
    top = sorted(all_upcoming, key=lambda x: x[1]["_prob"], reverse=True)[:3]
    cols = st.columns(len(top))
    for col, (slug, pick) in zip(cols, top):
        col.metric(label=f"{pick['Model pick']} ({slug})",
                   value=pick["Win prob."],
                   delta=f"{pick['Confidence']} confidence")
        col.write(pick["_reason"])

tabs = st.tabs([LEAGUES[s]["label"] for s in chosen])
for tab, slug in zip(tabs, chosen):
    upcoming, results = league_data[slug]
    with tab:
        st.subheader("Upcoming — predictions")
        if upcoming:
            st.dataframe([{k: v for k, v in u.items() if not k.startswith("_")}
                          for u in upcoming],
                         use_container_width=True, hide_index=True)
        else:
            st.write("_No games scheduled today / tomorrow, or no data from ESPN._")

        st.subheader("Recent results + top players")
        if results:
            st.dataframe(results, use_container_width=True, hide_index=True)
        else:
            st.write("_No recent results._")

        if show_injuries:
            with st.expander(f"🩺 Injury report — {LEAGUES[slug]['label']}"):
                rows = injuries_for_league(LEAGUES[slug]["path"])
                if rows:
                    st.dataframe(rows, use_container_width=True, hide_index=True)
                else:
                    st.write("_No injury data._")

st.caption("Educational only — not financial / betting advice. "
           "Odds source: ESPN / DraftKings where published.")
