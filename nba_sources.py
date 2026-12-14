"""Adapters from nba_api responses to the scoreboard and box-score rows used by LeNbaCli."""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from threading import Lock

TIMEOUT = 4
# added this so a blocked NBA host doesn't delay every refresh while the backup feed is available.
retry_after = {}
TEAM_IDS = {
    "1": "ATL",
    "10": "HOU",
    "11": "IND",
    "12": "LAC",
    "13": "LAL",
    "14": "MIA",
    "15": "MIL",
    "16": "MIN",
    "17": "BKN",
    "18": "NY",
    "19": "ORL",
    "2": "BOS",
    "20": "PHI",
    "21": "PHX",
    "22": "POR",
    "23": "SAC",
    "24": "SA",
    "25": "OKC",
    "26": "UTAH",
    "27": "WSH",
    "28": "TOR",
    "29": "MEM",
    "3": "NO",
    "30": "CHA",
    "4": "CHI",
    "5": "CLE",
    "6": "DAL",
    "7": "DEN",
    "8": "DET",
    "9": "GS",
}


class Unavailable(Exception):
    """The NBA endpoint could not supply this request."""


def request(family, endpoint):
    if time.monotonic() < retry_after.get(family, 0):
        raise Unavailable("NBA.com is temporarily unavailable.")
    try:
        from requests import RequestException

        return endpoint()
    except ImportError as error:
        raise Unavailable("Install nba_api to use the NBA.com feed.") from error
    except (RequestException, KeyError, IndexError, TypeError, ValueError) as error:
        retry_after[family] = time.monotonic() + 90
        raise Unavailable(f"NBA.com {family} feed is unavailable.") from error


TEAM_ID_BY_CODE = {abbr: identity for identity, abbr in TEAM_IDS.items()}


def team_ids():
    return TEAM_IDS


def team_id_for_code(code):
    return TEAM_ID_BY_CODE.get(code, "")


def team_code(code):
    return {
        "GSW": "GS",
        "NYK": "NY",
        "NOP": "NO",
        "SAS": "SA",
        "UTA": "UTAH",
        "WAS": "WSH",
        "BRK": "BKN",
        "CHO": "CHA",
        "PHO": "PHX",
    }.get(code, code)


def team(raw):
    code = team_code(raw.get("teamTricode", ""))
    name = " ".join(
        value for key in ("teamCity", "teamName") if (value := raw.get(key))
    )
    standard_id = team_id_for_code(code)
    return {
        "id": standard_id or str(raw.get("teamId") or ""),
        "abbreviation": code,
        "displayName": name or code,
        "nbaId": raw.get("teamId"),
    }


def season_name(year):
    return f"{year - 1}-{year % 100:02d}"


def format_clock(value):
    match = re.fullmatch(r"PT(?:(\d+)M)?([\d.]+)S", value or "")
    if match:
        minutes = int(match[1] or 0)
        seconds = float(match[2])
        if minutes == 0 and seconds < 60:
            return f"{seconds:.1f}"
        return f"{minutes}:{int(seconds):02d}"
    return value or ""


def event(game, year=None):
    game_id = str(game["gameId"])
    if year is None:
        year = 2000 + int(game_id[3:5]) + 1
    starts = game.get("gameDateTimeUTC") or game.get("gameTimeUTC")
    time_valid = bool(starts and "T" in starts)
    if not time_valid:
        day = datetime.strptime(game["gameCode"][:8], "%Y%m%d")
        starts = day.replace(hour=19, tzinfo=timezone.utc).isoformat()
    else:
        instant = datetime.fromisoformat(starts.replace("Z", "+00:00"))
        starts = (
            instant if instant.tzinfo else instant.replace(tzinfo=timezone.utc)
        ).isoformat()
    detail = game.get("gameStatusText") or ""
    state = {1: "pre", 2: "in", 3: "post"}.get(int(game["gameStatus"]), "pre")
    status = {
        "pre": "STATUS_SCHEDULED",
        "in": "STATUS_IN_PROGRESS",
        "post": "STATUS_FINAL",
    }[state]
    if "postpon" in detail.casefold():
        status = "STATUS_POSTPONED"
    elif "cancel" in detail.casefold():
        status = "STATUS_CANCELED"
    period = int(game.get("period") or 0)
    clock = format_clock(game.get("gameClock"))
    if state == "in" and clock and period:
        quarter = (
            f"Q{period}"
            if period <= 4
            else ("OT" if period == 5 else f"{period - 4}OT")
        )
        detail = f"{quarter} {clock}"
    if not detail:
        detail = {"pre": "Scheduled", "in": "In progress", "post": "Final"}[state]
    sides = []
    for side in ("away", "home"):
        info = game[side + "Team"]
        sides.append({"homeAway": side, "team": team(info), "score": info.get("score")})
    venue = (game.get("arena") or {}).get("arenaName") or game.get("arenaName")
    return {
        "id": game_id,
        "date": starts,
        "source": "NBA.com",
        "season": {
            "year": year,
            "type": {"001": 1, "004": 3, "005": 5}.get(game_id[:3], 2),
        },
        "competitions": [
            {
                "date": starts,
                "timeValid": time_valid,
                "venue": {"fullName": venue or ""},
                "notes": [
                    {
                        "headline": " ".join(
                            game.get(key) or "" for key in ("gameLabel", "gameSubLabel")
                        ).strip()
                    }
                ],
                "competitors": sides,
                "status": {
                    "type": {
                        "name": status,
                        "state": state,
                        "completed": state == "post",
                        "description": detail,
                        "shortDetail": detail,
                    }
                },
            }
        ],
    }


def scoreboard(day):
    def load():
        from nba_api.live.nba.endpoints.scoreboard import ScoreBoard

        return ScoreBoard(timeout=TIMEOUT).get_dict()["scoreboard"]

    board = request("live", load)
    if board.get("gameDate") != day.isoformat():
        raise Unavailable("The NBA live feed is on a different date.")
    return [event(raw) for raw in board["games"] if raw.get("gameId")]


schedule_cache = {}
_schedule_lock = Lock()


def schedule(year):
    today = date.today()
    ttl = 3600 if year < today.year + (today.month >= 10) else 120
    with _schedule_lock:
        stamp, saved = schedule_cache.get(year, (0, ()))
        if saved and time.monotonic() - stamp < ttl:
            return saved

    def load():
        from nba_api.stats.endpoints.scheduleleaguev2 import ScheduleLeagueV2

        return ScheduleLeagueV2(season=season_name(year), timeout=TIMEOUT).get_dict()[
            "leagueSchedule"
        ]

    slate = request("stats", load)
    # did this so the league's current schedule can't accidentally stand in for a historical season.
    if slate.get("seasonYear") != season_name(year):
        raise Unavailable("NBA.com returned a different season.")
    games = []
    for group in slate["gameDates"]:
        for raw in group["games"]:
            if raw.get("gameId") and not raw.get("ifNecessary") and raw.get("gameCode"):
                games.append(event(raw, year))
    if not games:
        raise Unavailable("NBA.com did not list games for this season.")
    result = tuple(sorted(games, key=lambda game: game["date"]))
    with _schedule_lock:
        if len(schedule_cache) >= 8:
            schedule_cache.pop(next(iter(schedule_cache)))
        schedule_cache[year] = (time.monotonic(), result)
    return result


def roster(team_id, year):
    def load():
        from nba_api.stats.endpoints.commonteamroster import CommonTeamRoster
        from nba_api.stats.static.teams import get_teams

        code = team_ids().get(str(team_id))
        identity = next(
            (
                entry["id"]
                for entry in get_teams()
                if team_code(entry["abbreviation"]) == code
            ),
            None,
        )
        if identity is None:
            raise Unavailable("The NBA team ID is unavailable.")
        response = CommonTeamRoster(
            team_id=identity, season=season_name(year), timeout=TIMEOUT
        )
        rows = response.common_team_roster.get_dict()
        return [dict(zip(rows["headers"], values)) for values in rows["data"]]

    return tuple(
        (str(row.get("NUM") or "—"), row.get("POSITION") or "—", row["PLAYER"])
        for row in request("stats", load)
        if row.get("PLAYER")
    )


def box_player(player):
    stats = player.get("statistics") or {}

    def shooting(prefix):
        return f"{stats.get(prefix + 'Made', 0)}-{stats.get(prefix + 'Attempted', 0)}"

    labels = (
        "MIN",
        "PTS",
        "FG",
        "3PT",
        "FT",
        "REB",
        "AST",
        "STL",
        "BLK",
        "TO",
        "PF",
        "+/-",
    )
    values = [
        format_clock(stats.get("minutes")),
        stats.get("points", 0),
        shooting("fieldGoals"),
        shooting("threePointers"),
        shooting("freeThrows"),
        *(
            stats.get(name, 0)
            for name in (
                "reboundsTotal",
                "assists",
                "steals",
                "blocks",
                "turnovers",
                "foulsPersonal",
                "plusMinusPoints",
            )
        ),
    ]
    return labels, {
        "athlete": {
            "displayName": player.get("name") or player.get("nameI") or "Player"
        },
        "didNotPlay": str(player.get("played")) == "0",
        "reason": player.get("notPlayingDescription"),
        "stats": values,
    }


def box_team(raw):
    stats = raw.get("statistics") or {}
    if not stats:
        return None

    def shooting(prefix):
        return f"{stats.get(prefix + 'Made', 0)}-{stats.get(prefix + 'Attempted', 0)}"

    def pct(key):
        val = stats.get(key)
        if val is None:
            return "—"
        num = float(val)
        return f"{num * 100 if num <= 1 else num:.1f}%"

    entries = [
        ("Points", str(raw.get("score", stats.get("points", "—")))),
        ("Field Goals", shooting("fieldGoals")),
        ("Field Goal %", pct("fieldGoalsPercentage")),
        ("3-Pointers", shooting("threePointers")),
        ("3-Point %", pct("threePointersPercentage")),
        ("Free Throws", shooting("freeThrows")),
        ("Free Throw %", pct("freeThrowsPercentage")),
        ("Total Rebounds", str(stats.get("reboundsTotal", "—"))),
        ("Offensive Rebounds", str(stats.get("reboundsOffensive", "—"))),
        ("Defensive Rebounds", str(stats.get("reboundsDefensive", "—"))),
        ("Assists", str(stats.get("assists", "—"))),
        ("Steals", str(stats.get("steals", "—"))),
        ("Blocks", str(stats.get("blocks", "—"))),
        ("Turnovers", str(stats.get("turnovers", "—"))),
        ("Personal Fouls", str(stats.get("foulsPersonal", "—"))),
    ]
    for label, key in (
        ("Points in Paint", "pointsInThePaint"),
        ("Fast Break Points", "pointsFastBreak"),
        ("Points Off Turnovers", "pointsFromTurnovers"),
        ("Bench Points", "benchPoints"),
        ("Biggest Lead", "biggestLead"),
    ):
        if key in stats and stats[key] is not None:
            entries.append((label, str(stats[key])))
    return {
        "team": team(raw),
        "statistics": [
            {"label": label, "displayValue": value} for label, value in entries
        ],
    }


def summary(game_id, plays=False):
    def load_box():
        from nba_api.live.nba.endpoints.boxscore import BoxScore

        return BoxScore(game_id=game_id, timeout=TIMEOUT).get_dict()["game"]

    def load_plays():
        from nba_api.live.nba.endpoints.playbyplay import PlayByPlay

        return PlayByPlay(game_id=game_id, timeout=TIMEOUT).get_dict()["game"][
            "actions"
        ]

    if plays:
        with ThreadPoolExecutor(max_workers=2) as pool:
            box_future = pool.submit(request, "live", load_box)
            plays_future = pool.submit(request, "live", load_plays)
            game = box_future.result()
            raw_actions = None
            if int(game["gameStatus"]) >= 2:
                raw_actions = plays_future.result()
    else:
        game = request("live", load_box)
        raw_actions = None
    match = event(game)
    groups = []
    team_groups = []
    names = {}
    for raw in (game["awayTeam"], game["homeTeam"]):
        players = []
        for player in raw.get("players") or ():
            labels, row = box_player(player)
            players.append(row)
            names[player.get("personId")] = row["athlete"]["displayName"]
        if players:
            groups.append(
                {
                    "team": team(raw),
                    "statistics": [{"labels": labels, "athletes": players}],
                }
            )
        team_row = box_team(raw)
        if team_row:
            team_groups.append(team_row)
    actions = []
    if raw_actions:
        for action in raw_actions:
            description = action.get("description") or ""
            assist_id = action.get("assistPersonId")
            assist = (
                (names.get(assist_id) or action.get("assistPlayerNameInitial"))
                if assist_id
                else ""
            )
            # added this because the NBA feed sometimes sends assists in a separate field from the description.
            if assist and "assist" not in description.casefold():
                description += f" ({assist} assists)"
            kind = action.get("actionType") or ""
            shot = bool(action.get("isFieldGoal")) or kind == "freethrow"
            points = {"2pt": 2, "3pt": 3}.get(kind)
            team_id = next(
                (
                    side["team"]["id"]
                    for side in match["competitions"][0]["competitors"]
                    if side["team"]["nbaId"] == action.get("teamId")
                ),
                None,
            )
            actions.append(
                {
                    "id": action.get("actionNumber"),
                    "period": {"number": action.get("period") or 0},
                    "clock": {"displayValue": format_clock(action.get("clock"))},
                    "team": {"id": team_id},
                    "awayScore": action.get("scoreAway"),
                    "homeScore": action.get("scoreHome"),
                    "type": {
                        "text": (action.get("subType") or kind)
                        .replace("_", " ")
                        .title()
                    },
                    "shootingPlay": shot,
                    "pointsAttempted": points,
                    "scoringPlay": action.get("shotResult") == "Made",
                    "text": description,
                }
            )
    return {
        "boxscore": {"players": groups, "teams": team_groups},
        "plays": actions,
    }, match
