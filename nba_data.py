"""Combine NBA.com, Basketball Reference, and backup ESPN data for the app."""

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import basketball_records
import nba_sources

SITE = "https://site.api.espn.com"
WEB = "https://site.web.api.espn.com"
NBA = f"{SITE}/apis/site/v2/sports/basketball/nba"
COMMON = f"{WEB}/apis/common/v3/sports/basketball/nba"
STANDINGS = f"{SITE}/apis/v2/sports/basketball/nba/standings"
ET = ZoneInfo("America/New_York")
MISSING = "—"


class DataError(Exception):
    """A source or lookup could not provide the requested data."""


_session = None
_session_lock = Lock()


def _http_session():
    global _session
    if _session is not None:
        return _session
    with _session_lock:
        if _session is not None:
            return _session
        try:
            import requests
            from requests.adapters import HTTPAdapter

            session = requests.Session()
            adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            session.headers.update(
                {"Accept": "application/json", "User-Agent": "LeNbaCli/1.0"}
            )
            _session = session
        except ImportError:
            _session = False
    return _session


class _TTLCache:
    def __init__(self, maxsize=32):
        self.maxsize = maxsize
        self._items = {}
        self._lock = Lock()

    def get(self, key, ttl):
        now = monotonic()
        with self._lock:
            entry = self._items.get(key)
            if entry is not None and now - entry[0] < ttl:
                return entry[1]
        return None

    def set(self, key, value):
        with self._lock:
            if key not in self._items and len(self._items) >= self.maxsize:
                del self._items[next(iter(self._items))]
            self._items[key] = (monotonic(), value)


def get_json(url, **params):
    session = _http_session()
    if session:
        import requests

        try:
            response = session.get(url, params=params or None, timeout=15)
            response.raise_for_status()
            return response.json()
        except requests.HTTPError as error:
            code = error.response.status_code if error.response is not None else "?"
            raise DataError(
                f"ESPN returned HTTP {code}. Check the query or try again later."
            ) from error
        except requests.RequestException as error:
            raise DataError(f"Could not reach ESPN ({error}).") from error
        except ValueError as error:
            raise DataError("ESPN returned unreadable data. Try again later.") from error

    if params:
        url += "?" + urlencode(params)
    request = Request(
        url, headers={"Accept": "application/json", "User-Agent": "LeNbaCli/1.0"}
    )
    try:
        with urlopen(request, timeout=15) as response:
            return json.load(response)
    except HTTPError as error:
        raise DataError(
            f"ESPN returned HTTP {error.code}. Check the query or try again later."
        ) from error
    except (URLError, OSError) as error:
        raise DataError(
            f"Could not reach ESPN ({getattr(error, 'reason', error)})."
        ) from error
    except (UnicodeError, ValueError) as error:
        raise DataError("ESPN returned unreadable data. Try again later.") from error


def now():
    return datetime.now(ET)


def eastern(iso_date):
    return datetime.fromisoformat(iso_date.replace("Z", "+00:00")).astimezone(ET)


def espn_scoreboard(day=None):
    params = {"dates": day.strftime("%Y%m%d")} if day else {}
    return get_json(f"{NBA}/scoreboard", **params)


def scoreboard(day=None):
    today = now().date()
    if day is None or day == today:
        try:
            events = nba_sources.scoreboard(today)
            year = (
                events[0]["season"]["year"]
                if events
                else today.year + (today.month >= 10)
            )
            return {
                "events": events,
                "leagues": [{"season": {"year": year}}],
                "source": "NBA.com",
            }
        except (nba_sources.Unavailable, KeyError, ValueError):
            pass
    return espn_scoreboard(day)


def games_on_day(day):
    # added this so a calendar view uses the same Eastern date printed on every game row.
    games = scoreboard(day)["events"]
    return sorted(
        (game for game in games if eastern(game["date"]).date() == day),
        key=lambda game: game["date"],
    )


def month_games(year, month):
    try:
        slate = nba_sources.schedule(year + (month >= 9))
        events = [
            game
            for game in slate
            if (eastern(game["date"]).year, eastern(game["date"]).month)
            == (year, month)
        ]
        if events:
            return events
    except (nba_sources.Unavailable, KeyError, TypeError, ValueError):
        pass
    return espn_month_games(year, month)


def espn_month_games(year, month):
    return get_json(f"{NBA}/scoreboard", dates=f"{year}{month:02d}", limit=1000)[
        "events"
    ]


def season_year():
    data = scoreboard()
    return data["leagues"][0]["season"]["year"]


def calendar_season_year():
    today = now().date()
    return today.year + (today.month >= 10)


def season_label(year):
    return f"{year - 1}-{year % 100:02d}"


def season_games(year):
    try:
        return list(nba_sources.schedule(year))
    except (nba_sources.Unavailable, KeyError, TypeError, ValueError):
        pass
    # added this because ESPN's monthly slates cover the league, including playoff runs into October.
    months = [(year - 1, month) for month in range(9, 13)]
    months.extend((year, month) for month in range(1, 11))

    def load_month(month):
        calendar_year, number = month
        try:
            return espn_month_games(calendar_year, number)
        except DataError as error:
            raise DataError(
                f"Schedule unavailable for {calendar_year}-{number:02d}. {error}"
            ) from error

    with ThreadPoolExecutor(max_workers=10) as pool:
        events = {
            event["id"]: event
            for month in pool.map(load_month, months)
            for event in month
            if event.get("season", {}).get("year") == year
        }
    return sorted(events.values(), key=lambda event: event["date"])


def game_status(event):
    return event["competitions"][0]["status"]["type"]


def matchup_key(event):
    teams = {
        side["homeAway"]: (side.get("team") or {}).get("id")
        for side in event["competitions"][0]["competitors"]
    }
    if teams.get("away") and teams.get("home"):
        return (
            eastern(event["date"]).date().isoformat(),
            str(teams["away"]),
            str(teams["home"]),
        )
    return event["id"]


def opening_games(events):
    marked = {}
    seen = set()
    opening_day = None
    for event in sorted(events, key=lambda item: eastern(item["date"])):
        if (event.get("season") or {}).get("type") != 2:
            continue
        if game_status(event).get("name") in (
            "STATUS_POSTPONED",
            "STATUS_CANCELED",
            "STATUS_CANCELLED",
        ):
            continue
        teams = [
            (side.get("team") or {}) for side in event["competitions"][0]["competitors"]
        ]
        if len(teams) != 2 or any(
            not team.get("id") or not team.get("abbreviation") for team in teams
        ):
            continue
        day = eastern(event["date"]).date()
        opening_day = opening_day or day
        # added this so a team gets marked in its own first regular-season game even after opening night.
        first = tuple(
            team["abbreviation"] for team in teams if str(team["id"]) not in seen
        )
        seen.update(str(team["id"]) for team in teams)
        if day == opening_day or first:
            marked[matchup_key(event)] = (day == opening_day, first)
    return marked, len(seen)


def game_summary(game_id, *, plays=False, matchup=None):
    if re.fullmatch(r"00\d{8}", str(game_id)):
        try:
            return nba_sources.summary(str(game_id), plays=plays)
        except (nba_sources.Unavailable, KeyError, TypeError, ValueError) as error:
            if not matchup:
                raise DataError(
                    "NBA.com could not load this game. Try opening it from Games."
                ) from error
            day, away, home = matchup
            # added this so a listed NBA matchup can still open when NBA.com blocks the detail request.
            events = espn_scoreboard(date.fromisoformat(day))["events"]
            match = next(
                (
                    event
                    for event in events
                    if matchup_key(event) == (day, str(away), str(home))
                ),
                None,
            )
            if match is None:
                raise DataError(
                    "No backup box score is available for this matchup."
                ) from error
            summary, event = game_summary(match["id"])
            event["id"] = str(game_id)
            return summary, event
    summary = get_json(f"{NBA}/summary", event=game_id)
    header = summary["header"]
    competition = header["competitions"][0]
    event = {
        "id": header["id"],
        "date": competition["date"],
        "season": header.get("season"),
        "competitions": [competition],
    }
    return summary, event


@dataclass(frozen=True)
class RosterPlayer:
    number: str
    position: str
    name: str
    profile_id: str


_roster_cache = _TTLCache(maxsize=32)


def team_roster(team_id, year, team_name=""):
    if not team_id:
        return ()
    cache_key = (str(team_id), year)
    ttl = 3600 if year and year < calendar_season_year() else 300
    cached = _roster_cache.get(cache_key, ttl)
    if cached is not None:
        return cached
    result = _load_team_roster(team_id, year, team_name)
    if result:
        _roster_cache.set(cache_key, result)
    return result


def _load_team_roster(team_id, year, team_name=""):
    if year:
        try:
            players = nba_sources.roster(team_id, year)
            if players:
                return tuple(
                    RosterPlayer(number, position, name, f"name:{name}")
                    for number, position, name in players
                )
        except (nba_sources.Unavailable, KeyError, TypeError, ValueError):
            pass
    if year and team_name:
        try:
            players = basketball_records.roster(team_name, year)
            if players:
                return tuple(
                    RosterPlayer(
                        row["number"] or MISSING,
                        (
                            "".join(word[0] for word in row["position"].value.split())
                            if row["position"]
                            else MISSING
                        ),
                        row["name"],
                        f"bref:{row['slug']}",
                    )
                    for row in players
                )
        except (
            basketball_records.Unavailable,
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
        ):
            pass
    params = {"season": year} if year else {}
    payload = get_json(f"{NBA}/teams/{team_id}/roster", **params)
    reported = (payload.get("season") or {}).get("year")
    # did this so ESPN's current roster doesn't get shown for a different season.
    if year and reported is not None and year != reported:
        return ()
    players = []
    for player in payload.get("athletes") or ():
        name = player.get("displayName") or player.get("fullName")
        if name:
            players.append(
                RosterPlayer(
                    str(player.get("jersey") or MISSING),
                    (player.get("position") or {}).get("abbreviation") or MISSING,
                    name,
                    str(player.get("id") or f"name:{name}"),
                )
            )
    return tuple(players)


@dataclass(frozen=True)
class Play:
    id: str
    period: str
    clock: str
    team: str
    score: str
    shot: str
    description: str
    scored: bool


def play_log(summary, event):
    teams = {
        str(side["team"]["id"]): side["team"].get("abbreviation", MISSING)
        for side in event["competitions"][0]["competitors"]
        if side.get("team")
    }
    entries = []
    # did this so new plays appear at the top and ESPN's assist attribution stays with the shot.
    for index, play in enumerate(summary.get("plays") or ()):
        period = (play.get("period") or {}).get("number", 0)
        label = f"Q{period}" if period else MISSING
        if period > 4:
            label = "OT" if period == 5 else f"{period - 4}OT"
        clock = (play.get("clock") or {}).get("displayValue", MISSING)
        team = teams.get(str((play.get("team") or {}).get("id")), MISSING)
        away, home = play.get("awayScore"), play.get("homeScore")
        score = f"{away}–{home}" if away is not None and home is not None else MISSING
        kind = (play.get("type") or {}).get("text") or ""
        shot = ""
        if play.get("shootingPlay"):
            points = play.get("pointsAttempted")
            shot = f"{points}-pt {kind}".strip() if points in (2, 3) else kind
        description = play.get("text") or play.get("shortDescription") or kind
        if description:
            entries.append(
                Play(
                    str(play.get("id") or play.get("sequenceNumber") or index),
                    label,
                    clock,
                    team,
                    score,
                    shot,
                    description,
                    bool(play.get("scoringPlay")),
                )
            )
    return tuple(reversed(entries))


def game_team_stats(summary, event):
    sides = {
        side["homeAway"]: side.get("team") or {}
        for side in event["competitions"][0]["competitors"]
    }
    away_team, home_team = sides.get("away", {}), sides.get("home", {})
    away_label = away_team.get("displayName") or away_team.get("abbreviation") or "Away"
    home_label = home_team.get("displayName") or home_team.get("abbreviation") or "Home"
    away_keys = {
        str(away_team.get("id") or ""),
        (away_team.get("abbreviation") or "").upper(),
    } - {""}
    home_keys = {
        str(home_team.get("id") or ""),
        (home_team.get("abbreviation") or "").upper(),
    } - {""}

    def match_side(team_obj):
        keys = {
            str(team_obj.get("id") or ""),
            (team_obj.get("abbreviation") or "").upper(),
        } - {""}
        if keys & away_keys:
            return "away"
        if keys & home_keys:
            return "home"
        return ""

    box = summary.get("boxscore") or {}
    teams = box.get("teams") or ()
    by_side = {}
    order = []
    for index, entry in enumerate(teams):
        side = match_side(entry.get("team") or {}) or ("away" if index == 0 else "home")
        values = {}
        for stat in entry.get("statistics") or ():
            label = (
                stat.get("label") or stat.get("abbreviation") or stat.get("name") or ""
            )
            val = stat.get("displayValue")
            if label and val is not None:
                if label not in order:
                    order.append(label)
                values[label] = str(val)
        by_side[side] = values

    if order:
        rows = [
            (
                label,
                by_side.get("away", {}).get(label, MISSING),
                by_side.get("home", {}).get(label, MISSING),
            )
            for label in order
        ]
        return away_label, home_label, tuple(rows)

    # Fallback: aggregate team totals from player box scores when team stats are absent.
    players_box = box.get("players") or ()
    if not players_box:
        return away_label, home_label, ()

    def sum_players(entry):
        totals = {}
        shots = {}
        for group in entry.get("statistics") or ():
            labels = group.get("labels") or ()
            for athlete in group.get("athletes") or ():
                if athlete.get("didNotPlay"):
                    continue
                for label, raw_val in zip(labels, athlete.get("stats") or ()):
                    val = str(raw_val).strip()
                    if "-" in val and label in ("FG", "3PT", "FT"):
                        parts = val.split("-", 1)
                        if parts[0].isdigit() and parts[1].isdigit():
                            made, att = shots.get(label, (0, 0))
                            shots[label] = (made + int(parts[0]), att + int(parts[1]))
                    elif val.lstrip("-").isdigit() and label in (
                        "PTS",
                        "REB",
                        "AST",
                        "STL",
                        "BLK",
                        "TO",
                        "PF",
                    ):
                        totals[label] = totals.get(label, 0) + int(val)
        out = {}
        if "PTS" in totals:
            out["Points"] = str(totals["PTS"])
        for key, name, pct_name in (
            ("FG", "Field Goals", "Field Goal %"),
            ("3PT", "3-Pointers", "3-Point %"),
            ("FT", "Free Throws", "Free Throw %"),
        ):
            if key in shots:
                made, att = shots[key]
                out[name] = f"{made}-{att}"
                out[pct_name] = f"{made / att * 100:.1f}%" if att else "0.0%"
        for key, name in (
            ("REB", "Total Rebounds"),
            ("AST", "Assists"),
            ("STL", "Steals"),
            ("BLK", "Blocks"),
            ("TO", "Turnovers"),
            ("PF", "Personal Fouls"),
        ):
            if key in totals:
                out[name] = str(totals[key])
        return out

    agg = {}
    for index, entry in enumerate(players_box):
        side = match_side(entry.get("team") or {}) or ("away" if index == 0 else "home")
        agg[side] = sum_players(entry)
    labels = list(dict.fromkeys([*agg.get("away", {}), *agg.get("home", {})]))
    rows = [
        (
            label,
            agg.get("away", {}).get(label, MISSING),
            agg.get("home", {}).get(label, MISSING),
        )
        for label in labels
    ]
    return away_label, home_label, tuple(rows)


def playoff_round_from_event(event):
    competition = event["competitions"][0]
    notes = " ".join(
        note.get("headline", "") for note in competition.get("notes") or ()
    )
    stage, side = basketball_records.playoff_round(notes)
    game_id = str(event.get("id") or "")
    # NBA.com playoff game IDs follow 004YY00RSM where R is round 1-4.
    if re.fullmatch(r"004\d{7}", game_id) and game_id[7] in "1234":
        return int(game_id[7]), side
    return stage, side


def playoff_rounds(events):
    rounds = {}
    playoff_events = sorted(
        (event for event in events if (event.get("season") or {}).get("type") == 3),
        key=lambda event: eastern(event["date"]),
    )
    if not playoff_events:
        return rounds
    series_stage = {}
    team_opponents = {}
    unresolved = []
    for event in playoff_events:
        stage, side = playoff_round_from_event(event)
        competition = event["competitions"][0]
        teams = tuple(
            sorted(
                str(
                    (row.get("team") or {}).get("id")
                    or (row.get("team") or {}).get("abbreviation")
                    or ""
                )
                for row in competition.get("competitors") or ()
            )
        )
        if len(teams) == 2 and all(teams):
            a, b = teams
            seen_a = team_opponents.setdefault(a, [])
            seen_b = team_opponents.setdefault(b, [])
            if b not in seen_a:
                seen_a.append(b)
            if a not in seen_b:
                seen_b.append(a)
        if stage:
            rounds[matchup_key(event)] = (stage, side)
            if len(teams) == 2 and all(teams):
                series_stage[teams] = (stage, side)
        else:
            unresolved.append((event, teams))
    for event, teams in unresolved:
        if len(teams) == 2 and all(teams):
            if teams in series_stage:
                rounds[matchup_key(event)] = series_stage[teams]
            else:
                a, b = teams
                inferred = min(
                    4, max(team_opponents[a].index(b), team_opponents[b].index(a)) + 1
                )
                series_stage[teams] = (inferred, "")
                rounds[matchup_key(event)] = (inferred, "")
    return rounds


def playoff_bracket(year, events=None, *, current=None):
    # added this so completed seasons can use Basketball Reference's published series results.
    current = current or calendar_season_year()
    if year < current:
        try:
            series = basketball_records.playoff_series(year)
            if series:
                return series, "Basketball Reference"
        except basketball_records.Unavailable:
            pass
    if callable(events):
        events = events()
    matchups = {}
    for game in events or ():
        if game.get("season", {}).get("type") != 3:
            continue
        competition = game["competitions"][0]
        teams = {
            side["team"].get("abbreviation"): side
            for side in competition["competitors"]
            if side.get("team")
        }
        if len(teams) != 2 or not all(teams):
            continue
        stage, region = playoff_round_from_event(game)
        key = tuple(sorted(teams))
        entry = matchups.setdefault(
            key, {"wins": dict.fromkeys(key, 0), "stage": (0, "")}
        )
        if stage:
            entry["stage"] = (stage, region)
        if game_status(game).get("completed"):
            scores = {
                code: (
                    row["score"].get("displayValue")
                    if isinstance(row.get("score"), dict)
                    else row.get("score")
                )
                for code, row in teams.items()
            }
            if (
                all(str(score).isdigit() for score in scores.values())
                and len(set(scores.values())) == 2
            ):
                winner = max(scores, key=lambda code: int(scores[code]))
                entry["wins"][winner] += 1
    # did this so a provider with no round label can still show the series without inventing a round.
    series = []
    for entry in matchups.values():
        stage, side = entry["stage"]
        first, second = sorted(entry["wins"], key=lambda code: -entry["wins"][code])
        series.append(
            (
                stage or 5,
                side,
                first,
                entry["wins"][first],
                second,
                entry["wins"][second],
            )
        )
    return sorted(series), ""


_reference_standings = _TTLCache(maxsize=12)


def reference_standings(year):
    ttl = 3600 if year < calendar_season_year() else 120
    payload = _reference_standings.get(year, ttl)
    if payload is None:
        payload = basketball_records.standings(year)
        _reference_standings.set(year, payload)
    return payload


def standings(year):
    try:
        return reference_standings(year)
    except (basketball_records.Unavailable, KeyError, TypeError, ValueError):
        pass
    return get_json(STANDINGS, season=year, type=2)


def team_record(team_id, year):
    try:
        conferences = reference_standings(year)["children"]
    except (basketball_records.Unavailable, KeyError, TypeError, ValueError):
        return ""
    # added this so a team profile shows the same Basketball Reference record as the standings.
    for conference in conferences:
        for entry in conference["standings"]["entries"]:
            if entry["team"]["id"] == team_id:
                stats = stat_map(entry["stats"])
                if stats["wins"].isdigit() and stats["losses"].isdigit():
                    return f"{stats['wins']}-{stats['losses']}"
    return ""


def stat_map(stats):
    return {stat["name"]: stat["displayValue"] for stat in stats}


# added this because nearby games and stat tables repeat the same team and player names.
@lru_cache(maxsize=4096)
def search_key(name):
    # did this so name searches work with or without accents and punctuation.
    folded = unicodedata.normalize("NFKD", name.casefold())
    return "".join(character for character in folded if character.isalnum())


TEAM_ALIASES = {
    "gsw": "gs",
    "nyk": "ny",
    "nop": "no",
    "sas": "sa",
    "uta": "utah",
    "was": "wsh",
    "brk": "bkn",
}


def matches_filter(query, *values):
    key = search_key(query)
    if not key:
        return True
    # added this so familiar team codes work in both lookup and filters.
    alias = TEAM_ALIASES.get(key, key)
    fields = (search_key(str(field)) for field in values if field)
    return any(alias == field or key in field for field in fields)


@lru_cache(maxsize=1)
def teams():
    league = get_json(f"{NBA}/teams", limit=100)["sports"][0]["leagues"][0]
    return [entry["team"] for entry in league["teams"]]


def find_team(query):
    key = search_key(query)
    key = TEAM_ALIASES.get(key, key)
    fields = ("id", "abbreviation", "displayName", "name", "location", "slug")
    matches = [
        team
        for team in teams()
        if key and any(key == search_key(team.get(field, "")) for field in fields)
    ]
    if len(matches) == 1:
        return matches[0]
    if matches:
        names = ", ".join(team["displayName"] for team in matches)
        raise DataError(f"Choose a team abbreviation for {names}.")
    raise DataError(
        f"No NBA team matched '{query}'. Run 'LeNbaCli teams' to see team abbreviations."
    )


def find_player(query):
    if query.isascii() and query.isdecimal():
        return query

    data = get_json(f"{WEB}/apis/search/v2", query=query, type="player", limit=40)
    candidates = {}
    for group in data["results"]:
        if group["type"] != "player":
            continue
        for player in group["contents"]:
            match = re.fullmatch(r"s:40~l:46~a:(\d+)", player.get("uid", ""))
            if match:
                candidates[match[1]] = player
    exact = {
        athlete_id: player
        for athlete_id, player in candidates.items()
        if search_key(player["displayName"]) == search_key(query)
    }
    if len(exact) == 1 or len(candidates) == 1:
        return next(iter(exact or candidates))
    if exact:
        # did this so identical ESPN search entries favor the profile with a listed team.
        with_team = [
            athlete_id for athlete_id, player in exact.items() if player.get("subtitle")
        ]
        if len(with_team) == 1:
            return with_team[0]
    if not candidates:
        raise DataError(
            f"No NBA player matched '{query}'. Try a full name or ESPN player ID."
        )
    choices = "\n".join(
        f"  {athlete_id:>8}  {player['displayName']}  {player.get('subtitle', '')}".rstrip()
        for athlete_id, player in list((exact or candidates).items())[:12]
    )
    raise DataError(
        f"Multiple players matched '{query}'. Run 'LeNbaCli player ID' with one of these:\n{choices}"
    )


def player_profile(athlete_id):
    if str(athlete_id).startswith("name:"):
        name = str(athlete_id).split(":", 1)[1]
        try:
            slug, _ = basketball_records.player_page(name, search_key(name))
            return player_profile(f"bref:{slug}")
        except (basketball_records.Unavailable, KeyError, TypeError, ValueError):
            return player_profile(find_player(name))
    if str(athlete_id).startswith("bref:"):
        slug = str(athlete_id).split(":", 1)[1]
        finals = {(year, winner) for year, winner, _ in finals_records()}
        try:
            return basketball_records.profile_for_slug(slug, finals)
        except (
            basketball_records.Unavailable,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            name = basketball_records.awards_index()["labels"].get(slug)
            if not name:
                raise DataError(
                    "Basketball Reference could not load this player."
                ) from error
            # added this so an award winner's profile can still open when Basketball Reference is unavailable.
            return player_profile(find_player(name))
    url = f"{COMMON}/athletes/{athlete_id}"
    with ThreadPoolExecutor(max_workers=5) as pool:
        profile_future = pool.submit(get_json, url)
        stats_future = pool.submit(get_json, f"{url}/stats")
        bio_future = pool.submit(get_json, f"{url}/bio")
        post_future = pool.submit(get_json, f"{url}/stats", seasontype=3)
        profile = profile_future.result()
        athlete = profile["athlete"]
        name = athlete["displayName"]
        key = search_key(name)
        # Start Basketball Reference as soon as the player name is known so it overlaps with ESPN stats/bio.
        bref_future = pool.submit(basketball_records.player_page, name, key)
        stats = stats_future.result()
        bio = bio_future.result()
        try:
            post_stats = post_future.result()
        except DataError:
            post_stats = {}
        slug = basketball_records.awards_index()["names"].get(key)
        badges = ()
        bref_result = None
        try:
            bref_result = bref_future.result()
        except (basketball_records.Unavailable, KeyError, TypeError, ValueError):
            pass
    post_avg = regular_averages(post_stats)
    if post_avg:
        stats = {
            **stats,
            "teams": {**(post_stats.get("teams") or {}), **(stats.get("teams") or {})},
            "categories": [
                *(stats.get("categories") or ()),
                {**post_avg, "name": "playoff_averages"},
            ],
        }
    awards = bio.get("awards", [])
    if bref_result is not None:
        try:
            slug, page = bref_result
            finals = {(year, winner) for year, winner, _ in finals_records()}
            stats, badges = basketball_records.career_stats(page, stats, finals)
        except (basketball_records.Unavailable, KeyError, TypeError, ValueError):
            pass
    if slug:
        awards = basketball_records.awards_for(slug, awards, badges)
    return athlete, stats, awards


def regular_averages(stats):
    return next(
        (item for item in stats.get("categories", ()) if item["name"] == "averages"), {}
    )


def playoff_averages(stats):
    return next(
        (
            item
            for item in stats.get("categories", ())
            if item["name"] == "playoff_averages"
        ),
        {},
    )


def player_teams(athlete, stats, year):
    current = athlete.get("team") or {}
    active = (athlete.get("status") or {}).get("type") == "active"
    if year is None and current.get("displayName"):
        return ("Current team" if active else "Last listed team"), (current,)

    history = regular_averages(stats).get("statistics") or ()
    label = "Teams this season" if year else "Last recorded season"
    season = year or max((row["season"]["year"] for row in history), default=None)
    teams = stats.get("teams") or {}
    # added this so a player can show both teams from a trade season without showing a totals row as a team.
    clubs = {}
    for row in history:
        if row["season"]["year"] == season:
            team = teams.get(row.get("teamSlug")) or {}
            if team.get("id") and team.get("displayName"):
                clubs[team["id"]] = team
    if year is None and active:
        label = "Latest recorded team"
    return label, tuple(clubs.values())


@lru_cache(maxsize=1)
def finals_records():
    path = Path(__file__).with_name("team_finals.json")
    with path.open(encoding="utf-8") as source:
        return json.load(source)["finals"]


def franchise_finals(team_id, name):
    # did this so a franchise keeps its Finals history after a move or name change.
    # defunct teams are matched by name because they don't have a modern ESPN franchise id.
    keys = {str(team_id), name}
    titles, runners_up = [], []
    for year, winner, runner_up in finals_records():
        if winner in keys:
            titles.append(year)
        elif runner_up in keys:
            runners_up.append(year)
    return titles, runners_up


@lru_cache(maxsize=1)
def championship_records():
    path = Path(__file__).with_name("championships.json")
    with path.open(encoding="utf-8") as source:
        records = json.load(source)
    return {
        search_key(name): (titles, roster)
        for name, titles, roster in records["players"]
    }


def player_championships(name, debut_year=0):
    key = search_key(name)
    # added this because ESPN and the championship index spell a few names differently.
    aliases = {
        "earvinjohnson": "magicjohnson",
        "earvinmagicjohnson": "magicjohnson",
        "ronartest": "mettaworldpeace",
        "mettasandifordartest": "mettaworldpeace",
    }
    if key == "mattguokas":
        key = "mattguokasjr" if debut_year >= 1967 else "mattguokassr"
    return championship_records().get(aliases.get(key, key), ([], []))
