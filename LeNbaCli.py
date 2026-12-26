#!/usr/bin/env python3
"""NBA scores, schedules, and stats for the terminal."""

import argparse
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from textwrap import wrap

import nba_data as data

PLAYER_COLUMNS = (
    ("GP", "gamesPlayed"),
    ("MIN", "avgMinutes"),
    ("PTS", "avgPoints"),
    ("REB", "avgRebounds"),
    ("AST", "avgAssists"),
    ("STL", "avgSteals"),
    ("BLK", "avgBlocks"),
    ("FG%", "fieldGoalPct"),
    ("3P%", "threePointFieldGoalPct"),
    ("FT%", "freeThrowPct"),
)
# added this so player sorting and leader filters share the same stat lookup.
PLAYER_STATS = {label.lower(): key for label, key in PLAYER_COLUMNS}
LEADER_STATS = {label: PLAYER_STATS[label] for label in PLAYER_STATS if label != "gp"}
TEAM_COLUMNS = (
    ("W", "wins", "Wins", True),
    ("L", "losses", "Losses", False),
    ("PCT", "winPercent", "Win percentage", True),
    ("GB", "gamesBehind", "Games behind", False),
    ("PF/G", "avgPointsFor", "Points for per game", True),
    ("PA/G", "avgPointsAgainst", "Points allowed per game", False),
    ("DIFF", "differential", "Point differential", True),
    ("STRK", "streak", "Streak", True),
)
TEAM_SORT = {"seed": ("# Conference rank", False), "name": ("TEAM Team name", False)}
TEAM_SORT.update(
    {
        key: (f"{label:<5} {description}", desc)
        for label, key, description, desc in TEAM_COLUMNS
    }
)
PLAYER_SORT = {"name": ("PLAYER Player name", False), "team": ("TEAM   Team", False)}
PLAYER_SORT.update(
    {
        label.lower(): (f"{label:<6} {description}", True)
        for (label, _), description in zip(
            PLAYER_COLUMNS,
            (
                "Games played",
                "Minutes per game",
                "Points per game",
                "Rebounds per game",
                "Assists per game",
                "Steals per game",
                "Blocks per game",
                "Field goal percentage",
                "Three-point percentage",
                "Free throw percentage",
            ),
        )
    }
)
PHASES = {"preseason": 1, "regular": 2, "play-in": 5, "playoffs": 3}
COLOR = (
    sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.getenv("TERM") != "dumb"
)


def color(value, code):
    return f"\033[{code}m{value}\033[0m" if COLOR else value


def heading(title, write=print):
    write(color(title, "1;33") if write is print else title)


def table(headers, rows, right=(), write=print, targets=None):
    rows = [tuple(map(str, row)) for row in rows]
    if not rows:
        return
    widths = [max(map(len, column)) for column in zip(headers, *rows)]

    def line(row):
        cells = [
            cell.rjust(width) if index in right else cell.ljust(width)
            for index, (cell, width) in enumerate(zip(row, widths))
        ]
        return "  ".join(cells).rstrip()

    write(color(line(headers), "1") if write is print else line(headers))
    write("  ".join("─" * width for width in widths))
    for index, row in enumerate(rows):
        # added this so the terminal can open the exact row without reading its display text.
        if targets is None:
            write(line(row))
        else:
            write(line(row), targets[index])


def score(side):
    value = side.get("score")
    if isinstance(value, dict):
        value = value.get("displayValue")
    return value if value is not None and value != "" else data.MISSING


def team_name(team):
    return team.get("displayName") or team.get("abbreviation") or "TBD"


def game_row(event):
    competition = event["competitions"][0]
    sides = {side["homeAway"]: side for side in competition["competitors"]}
    away, home = sides.get("away", {}), sides.get("home", {})
    status = data.game_status(event)
    starts = data.eastern(event["date"])
    detail = status.get("shortDetail") or status["description"]
    result = data.MISSING
    if status["state"] == "in" or status.get("completed"):
        result = f"{score(away)}–{score(home)}"
    if status["state"] == "in":
        detail = f"LIVE · {detail}"
    if status["name"] == "STATUS_SCHEDULED":
        time_valid = competition.get("timeValid", event.get("timeValid", True))
        detail = starts.strftime("%I:%M %p").lstrip("0") if time_valid else "Time TBD"
    return (
        starts.date().isoformat(),
        team_name(away.get("team", {})),
        team_name(home.get("team", {})),
        result,
        detail,
        event["id"],
    )


def print_games(title, events, empty, write=print):
    heading(title, write=write)
    if events:
        table(
            ("DATE (ET)", "AWAY", "HOME", "SCORE", "STATUS (ET)", "GAME ID"),
            (game_row(event) for event in events),
            right=(3, 5),
            write=write,
        )
    else:
        write(empty)


def with_team(events, query):
    if not query:
        return events
    team = data.find_team(query)
    return [
        event
        for event in events
        if any(
            side.get("team", {}).get("id") == team["id"]
            for side in event["competitions"][0]["competitors"]
        )
    ]


def daily_games(today, live=False):
    events = data.scoreboard(today)["events"]
    if not live:
        return events
    # added yesterday's slate so games still going after midnight stay visible.
    yesterday = data.scoreboard(today - timedelta(days=1))["events"]
    return list(
        {
            event["id"]: event
            for event in yesterday + events
            if data.game_status(event)["state"] == "in"
        }.values()
    )


def daily(args):
    while True:
        today = getattr(args, "date", None) or data.now().date()
        live = args.command == "live"
        try:
            events = with_team(daily_games(today, live), args.team)
            if args.watch and sys.stdout.isatty():
                print("\033[H\033[2J", end="")
            title = "NBA · Live games" if live else f"NBA · {today:%A, %B %d, %Y}"
            empty = (
                "No NBA games are live right now."
                if live
                else "No NBA games found for this date."
            )
            print_games(title, events, empty)
            if args.watch:
                updated = data.now().strftime("%H:%M:%S")
                print(
                    f"\nUpdated {updated} ET · Every {args.watch}s · Ctrl+C to stop",
                    flush=True,
                )
        except data.DataError as error:
            if not args.watch:
                raise
            print(
                f"LeNbaCli: {error} Retrying in {args.watch}s.",
                file=sys.stderr,
                flush=True,
            )
        if not args.watch:
            return
        time.sleep(args.watch)


def choose_year(args):
    return args.season if args.season is not None else data.season_year()


def games_for_season(year, command, team=None, phase=None):
    events = with_team(data.season_games(year), team)
    if phase:
        events = [event for event in events if event["season"]["type"] == PHASES[phase]]
    if command == "schedule":
        events = [
            event
            for event in events
            if data.game_status(event)["name"] == "STATUS_SCHEDULED"
        ]
    elif command == "results":
        events = [
            event
            for event in reversed(events)
            if data.game_status(event).get("completed")
        ]
    return events


def season_schedule(args):
    day = getattr(args, "date", None)
    if day is not None:
        # added this so jumping to a date can show completed games too.
        events = with_team(data.games_on_day(day), args.team)
        if args.season:
            events = [
                event for event in events if event["season"]["year"] == args.season
            ]
        if args.phase:
            events = [
                event
                for event in events
                if event["season"]["type"] == PHASES[args.phase]
            ]
        title = f"NBA · Schedule · {day:%A, %B %d, %Y}"
    else:
        year = choose_year(args)
        events = games_for_season(year, args.command, args.team, args.phase)
        titles = {
            "schedule": "Scheduled games",
            "results": "Past results",
            "season": "All games",
        }
        title = f"NBA · {data.season_label(year)} · {titles[args.command]}"
    if not args.phase:
        # did this so the plain schedule also keeps preseason behind its explicit phase.
        events = [
            event
            for event in events
            if (event.get("season") or {}).get("type") != PHASES["preseason"]
        ]
    print_games(title, events[: args.limit], "No games matched this season and filter.")


def sorted_rows(rows, value, descending):
    # did this so a missing stat stays at the bottom in either direction.
    known, missing = [], []
    for row in rows:
        key = value(row)
        if key is None:
            missing.append(row)
        else:
            known.append((key, row))
    return [
        row for _, row in sorted(known, key=lambda item: item[0], reverse=descending)
    ] + missing


def team_stat_value(value):
    if value and len(value) > 1 and value[0] in "WL" and value[1:].isdigit():
        return int(value[1:]) * (-1 if value[0] == "L" else 1)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def standings(args, write=print, payload=None, selectable=False):
    year = choose_year(args)
    payload = data.standings(year) if payload is None else payload
    sort = getattr(args, "sort", "seed")
    descending = getattr(args, "descending", False)
    query = getattr(args, "filter", "")
    heading(f"NBA · {data.season_label(year)} standings", write=write)
    matched = False
    for conference in payload["children"]:
        if args.conference and conference["abbreviation"].lower() != args.conference:
            continue
        entries = [
            (entry["team"], data.stat_map(entry["stats"]))
            for entry in conference["standings"]["entries"]
        ]
        # added this because ESPN's conference feed can interleave teams from different divisions.
        entries.sort(
            key=lambda entry: (
                (
                    int(entry[1]["playoffSeed"])
                    if entry[1].get("playoffSeed", "").isdigit()
                    and int(entry[1]["playoffSeed"]) > 0
                    else 99
                ),
                -(team_stat_value(entry[1].get("winPercent")) or 0),
            )
        )
        ranked = [
            (rank, team, stats)
            for rank, (team, stats) in enumerate(entries, 1)
            if data.matches_filter(
                query,
                team_name(team),
                team["abbreviation"],
                conference["abbreviation"],
                conference["name"],
            )
        ]
        if not ranked:
            continue

        def value(row):
            rank, team, stats = row
            if sort == "seed":
                return rank
            if sort == "name":
                return team_name(team).casefold()
            return team_stat_value(stats.get(sort))

        matched = True
        write("")
        heading(conference["name"], write=write)
        ordered = sorted_rows(ranked, value, descending)
        rows = [
            (
                rank,
                team_name(team),
                team["abbreviation"],
                *(stats.get(key, data.MISSING) for _, key, _, _ in TEAM_COLUMNS),
            )
            for rank, team, stats in ordered
        ]
        targets = (
            [(str(team["id"]), team_name(team)) for _, team, _ in ordered]
            if selectable
            else None
        )
        table(
            ("#", "TEAM", "ABBR", *(label for label, *_ in TEAM_COLUMNS)),
            rows,
            right=range(3, 11),
            write=write,
            targets=targets,
        )
    if not matched:
        write(
            "No teams matched the current filter."
            if query
            else "No standings available."
        )


def team_stats(args, write=print):
    year = choose_year(args)
    name = " ".join(args.name)
    team_id = getattr(args, "entity_id", "")
    team = {"id": team_id, "displayName": name} if team_id else data.find_team(name)
    with ThreadPoolExecutor(max_workers=2) as pool:
        stats_future = pool.submit(
            data.get_json,
            f"{data.NBA}/teams/{team['id']}/statistics",
            season=year,
            seasontype=2,
        )
        record_future = pool.submit(data.team_record, team["id"], year)
        payload = stats_future.result()
        ref_record = record_future.result()
    requested = payload.get("requestedSeason", {})
    available = requested.get("year", payload.get("season", {}).get("year")) == year
    # did this so a missing season can't show the current team's record as historical stats.
    profile = (payload.get("team") or team) if available else team
    heading(
        f"{team_name(profile)} · {data.season_label(year)} regular season", write=write
    )
    record = ref_record or (profile.get("recordSummary") if available else None)
    if record:
        write(f"Record {record}\n")
    groups = (
        payload.get("results", {}).get("stats", {}).get("categories", [])
        if available
        else []
    )
    keys = (
        "gamesPlayed",
        "avgPoints",
        "avgRebounds",
        "avgAssists",
        "avgSteals",
        "avgBlocks",
        "avgTurnovers",
        "fieldGoalPct",
        "threePointFieldGoalPct",
        "freeThrowPct",
    )
    stats = {stat["name"]: stat for group in groups for stat in group["stats"]}
    rows = [
        (stats[key]["displayName"], stats[key]["displayValue"])
        for key in keys
        if key in stats
    ]
    if rows:
        table(("STAT", "VALUE"), rows, right=(1,), write=write)
    else:
        write(f"No team statistics available for {data.season_label(year)}.")

    titles, runners_up = data.franchise_finals(team["id"], team_name(team))
    if year in titles:
        write("\nThis season · NBA Champion")
    elif year in runners_up:
        write("\nThis season · NBA Finals runner-up")
    write("")
    heading("Franchise achievements", write=write)
    write(f"NBA championships · {len(titles)}")
    write(f"NBA Finals appearances · {len(titles) + len(runners_up)}")
    for label, years in (("Title seasons", titles), ("Runner-up seasons", runners_up)):
        if years:
            write(label)
            for line in wrap(", ".join(map(str, years)), width=48):
                write(f"  {line}")
    return profile


def player_rankings(year):
    return data.get_json(
        f"{data.COMMON}/statistics/byathlete", season=year, seasontype=2, limit=1000
    )


def leaders(args, write=print, payload=None, selectable=False):
    year = choose_year(args)
    payload = player_rankings(year) if payload is None else payload
    categories = {
        category["name"]: category["names"] for category in payload["categories"]
    }
    sort = args.stat
    sort_stat = PLAYER_STATS.get(sort)
    query = getattr(args, "filter", "")
    descending = getattr(args, "descending", True)
    include_missing = getattr(args, "include_missing", False)
    entries = []
    for entry in payload["athletes"]:
        player = entry["athlete"]
        values = {}
        for category in entry["categories"]:
            values.update(zip(categories[category["name"]], category["values"]))
        if (
            values.get("gamesPlayed", 0) >= args.min_games
            and (include_missing or values.get(sort_stat) is not None)
            and data.matches_filter(
                query,
                player["displayName"],
                player.get("teamShortName"),
                player.get("teamName"),
                *(team.get("displayName") for team in player.get("teams") or ()),
            )
        ):
            entries.append((player, values))

    heading(
        f"NBA · {data.season_label(year)} player stats · {args.stat.upper()} · {args.min_games}+ GP",
        write=write,
    )
    if not entries:
        write("No player stats matched.")
        return

    def value(row):
        player, values = row
        if sort == "name":
            return player["displayName"].casefold()
        if sort == "team":
            return (player.get("teamShortName") or "").casefold() or None
        return values.get(sort_stat)

    entries.sort(key=lambda row: row[0]["displayName"])
    entries = sorted_rows(entries, value, descending)
    rows = []
    visible = entries[: args.limit]
    for rank, (player, values) in enumerate(visible, 1):
        cells = [
            (
                data.MISSING
                if values.get(key) is None
                else (
                    f"{values[key]:.0f}"
                    if key == "gamesPlayed"
                    else f"{values[key]:.1f}"
                )
            )
            for _, key in PLAYER_COLUMNS
        ]
        rows.append(
            (
                rank,
                player["displayName"],
                player.get("teamShortName", data.MISSING),
                *cells,
            )
        )
    targets = (
        [(str(player["id"]), player["displayName"]) for player, _ in visible]
        if selectable
        else None
    )
    table(
        ("#", "PLAYER", "TEAM", *(label for label, _ in PLAYER_COLUMNS)),
        rows,
        right=range(3, 13),
        write=write,
        targets=targets,
    )


def player_stats(args, write=print, profile=None):
    athlete_id = getattr(args, "entity_id", "") or data.find_player(" ".join(args.name))
    athlete, stats, awards = (
        data.player_profile(athlete_id) if profile is None else profile
    )
    name = athlete["displayName"]
    heading(f"{name} · NBA player · ID {athlete_id}", write=write)
    averages = data.regular_averages(stats)
    playoffs = data.playoff_averages(stats)
    labels = tuple(label for label, _ in PLAYER_COLUMNS)

    def average_rows(category):
        def stat_cells(values):
            by_label = dict(zip(category.get("labels", []), values))
            return tuple(by_label.get(label, data.MISSING) for label in labels)

        rows = []
        for entry in reversed(category.get("statistics", [])):
            year = entry["season"]["year"]
            if args.season and year != args.season:
                continue
            team = stats.get("teams", {}).get(entry.get("teamSlug"), {})
            rows.append(
                (
                    data.season_label(year),
                    team.get("abbreviation", data.MISSING),
                    *stat_cells(entry["stats"]),
                )
            )
        if args.season is None and category.get("totals"):
            rows.append(("Career", data.MISSING, *stat_cells(category["totals"])))
        return rows

    scope = f" · {data.season_label(args.season)}" if args.season else ""
    write("")
    heading(f"Regular season averages{scope}", write=write)
    regular_rows = average_rows(averages)
    if regular_rows:
        table(("SEASON", "TEAM", *labels), regular_rows, right=range(2, 12), write=write)
    else:
        write("No regular-season stats available for this selection.")

    write("")
    heading(f"Playoff averages{scope}", write=write)
    playoff_rows = average_rows(playoffs)
    if playoff_rows:
        table(("SEASON", "TEAM", *labels), playoff_rows, right=range(2, 12), write=write)
    else:
        write("No playoff stats available for this selection.")

    titles, roster_titles = data.player_championships(
        name, athlete.get("debutYear") or 0
    )
    titles = stats.get("championship_years", titles)
    award_rows = []
    nba_awards = [award for award in awards if award.get("league") == "nba"]
    # added Finals MVP seasons as a cross-check and to cover newer titles when ESPN has them.
    finals_mvp_years = {
        int(year)
        for award in nba_awards
        if award["name"] == "Finals MVP"
        for year in award.get("seasons", [])
        if str(year).isdecimal()
    }
    titles = sorted(set(titles) | finals_mvp_years, reverse=True)
    if titles:
        award_rows.append(
            ("NBA Champion", f"{len(titles)}x", ", ".join(map(str, titles)))
        )
    if roster_titles:
        award_rows.append(
            (
                "Champion roster · no playoff appearances",
                f"{len(roster_titles)}x",
                ", ".join(map(str, sorted(roster_titles, reverse=True))),
            )
        )
    award_rows.extend(
        (
            award["name"],
            award.get("displayCount", data.MISSING),
            ", ".join(map(str, award.get("seasons", []))),
        )
        for award in nba_awards
    )
    if args.season:
        # added this so the selected year's honors are visible above the full career list.
        honors = ["NBA Champion"] if args.season in titles else []
        honors.extend(
            award["name"]
            for award in nba_awards
            if str(args.season) in map(str, award.get("seasons", ()))
        )
        write("")
        heading("This season's honors", write=write)
        if honors:
            for line in wrap(", ".join(honors), width=58):
                write(line)
        else:
            write("No NBA honors are recorded for this season.")
    write("")
    heading("Career achievements", write=write)
    if award_rows:
        table(
            ("HONOR", "COUNT", "SEASON END YEARS"), award_rows, right=(1,), write=write
        )
    else:
        write("No NBA achievements found in the available records.")


def boxscore(args, write=print, selectable=False, summary_data=None):
    summary, event = (
        summary_data
        if summary_data is not None
        else data.game_summary(args.game_id, matchup=getattr(args, "matchup", None))
    )
    print_games(
        "NBA · Player stats" if selectable else "NBA · Box score",
        [event],
        "",
        write=write,
    )
    box = summary.get("boxscore") or {}
    for team in box.get("players", []):
        for group in team["statistics"]:
            write("")
            heading(team_name(team["team"]), write=write)
            rows = []
            targets = [] if selectable else None
            for entry in group["athletes"]:
                athlete = entry["athlete"]
                name = athlete["displayName"]
                if selectable:
                    profile_id = str(athlete.get("id") or f"name:{name}")
                    targets.append((profile_id, name))
                if entry.get("didNotPlay"):
                    rows.append(
                        (
                            f"{name} · {entry.get('reason') or 'DNP'}",
                            *([data.MISSING] * len(group["labels"])),
                        )
                    )
                else:
                    rows.append((name, *entry["stats"]))
            table(
                ("PLAYER", *group["labels"]),
                rows,
                right=range(1, len(group["labels"]) + 1),
                write=write,
                targets=targets,
            )
    if not box.get("players"):
        write("Player stats are unavailable for this game.")
    # added this so the game header can follow the latest score on the box score tab.
    return event


def play_by_play(args):
    summary, event = data.game_summary(args.game_id, plays=True)
    print_games("NBA · Play-by-play", [event], "")
    plays = data.play_log(summary, event)
    if plays:
        print()
        table(
            ("PER", "CLOCK", "TEAM", "SCORE", "SHOT TYPE", "PLAY"),
            (
                (
                    play.period,
                    play.clock,
                    play.team,
                    play.score,
                    play.shot or data.MISSING,
                    play.description,
                )
                for play in plays[: args.limit]
            ),
            right=(1, 3),
        )
    else:
        print("No play-by-play is available for this game yet.")


def interactive(args):
    # added this so explicit commands still work in scripts and the TUI owns real terminals.
    if (
        not sys.stdin.isatty()
        or not sys.stdout.isatty()
        or os.getenv("TERM") in (None, "dumb")
    ):
        raise data.DataError(
            "The interactive app needs a terminal. Use 'LeNbaCli today' for plain output."
        )
    import nba_tui

    nba_tui.run(
        season_games=games_for_season,
        game_row=game_row,
        reports={
            "teams": standings,
            "players": leaders,
            "team": team_stats,
            "player": player_stats,
            "box": boxscore,
        },
        stat_sources={"teams": data.standings, "players": player_rankings},
        stat_sorts={"teams": TEAM_SORT, "players": PLAYER_SORT},
        refresh=args.refresh,
    )


def parse_season(value):
    match = re.fullmatch(r"(\d{4})(?:-(\d{2}|\d{4}))?", value)
    if match:
        year = int(match[1])
        if match[2]:
            if match[2] not in {str(year + 1), f"{(year + 1) % 100:02d}"}:
                raise argparse.ArgumentTypeError("season years must be consecutive")
            year += 1
        if 1947 <= year <= 9998:
            return year
    raise argparse.ArgumentTypeError("use a season like 2025-26 or its end year, 2026")


def parse_date(value):
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("use a valid date in YYYY-MM-DD format")


def positive(value, minimum=1):
    try:
        number = int(value)
        if number >= minimum:
            return number
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f"use an integer of at least {minimum}")


def parse_game_id(value):
    if value.isascii() and value.isdecimal() and int(value) > 0:
        return value
    raise argparse.ArgumentTypeError("use the game ID shown in the scoreboard")


def add_season(parser):
    parser.add_argument(
        "--season",
        type=parse_season,
        metavar="YEAR",
        help="NBA season such as 2025-26 or its end year, 2026",
    )


def parser():
    root = argparse.ArgumentParser(
        prog="LeNbaCli", description="NBA live scores, box scores, and stats."
    )
    commands = root.add_subparsers(dest="command", required=True)

    sub = commands.add_parser(
        "tui", help="Open the interactive NBA dashboard (default)"
    )
    sub.set_defaults(run=interactive)
    sub.add_argument(
        "--refresh",
        type=positive,
        default=30,
        metavar="SECONDS",
        help="live update interval (default: 30 seconds)",
    )

    for command, description in (
        ("today", "Show today's games"),
        ("live", "Show games in progress"),
    ):
        sub = commands.add_parser(command, help=description)
        sub.set_defaults(run=daily)
        sub.add_argument("--team", help="filter by team abbreviation or name")
        sub.add_argument(
            "--watch",
            nargs="?",
            const=30,
            type=lambda value: positive(value, 10),
            metavar="SECONDS",
            help="refresh every 30 seconds or at your chosen interval",
        )
        if command == "today":
            sub.add_argument(
                "--date", type=parse_date, help="show scores for YYYY-MM-DD (ET)"
            )

    for command, description in (
        ("season", "Show a season's games"),
        ("schedule", "Show scheduled games"),
        ("results", "Show completed games"),
    ):
        sub = commands.add_parser(command, help=description)
        sub.set_defaults(run=season_schedule)
        add_season(sub)
        sub.add_argument("--team", help="filter by team abbreviation or name")
        sub.add_argument("--phase", choices=PHASES, help="filter by season phase")
        sub.add_argument(
            "--limit", type=positive, help="maximum number of games to print"
        )
        if command == "schedule":
            sub.add_argument(
                "--date", type=parse_date, help="show the slate for YYYY-MM-DD (ET)"
            )

    sub = commands.add_parser("teams", help="Show conference standings and team stats")
    sub.set_defaults(run=standings)
    add_season(sub)
    sub.add_argument("--conference", choices=("east", "west"))

    sub = commands.add_parser("team", help="Show regular-season stats for one team")
    sub.set_defaults(run=team_stats)
    add_season(sub)
    sub.add_argument("name", nargs="+", help="team abbreviation or name")

    sub = commands.add_parser(
        "player", help="Show player stats and career achievements"
    )
    sub.set_defaults(run=player_stats)
    add_season(sub)
    sub.add_argument("name", nargs="+", help="player name or ESPN player ID")

    sub = commands.add_parser("leaders", help="Rank players by a regular-season stat")
    sub.set_defaults(run=leaders)
    add_season(sub)
    sub.add_argument("--stat", choices=LEADER_STATS, default="pts")
    sub.add_argument("--limit", type=positive, default=15)
    sub.add_argument("--min-games", type=positive, default=1)

    sub = commands.add_parser("box", help="Show player box scores for a game")
    sub.set_defaults(run=boxscore)
    sub.add_argument(
        "game_id", type=parse_game_id, help="game ID shown on a scoreboard"
    )

    sub = commands.add_parser("plays", help="Show a game's play-by-play, newest first")
    sub.set_defaults(run=play_by_play)
    sub.add_argument(
        "game_id", type=parse_game_id, help="game ID shown on a scoreboard"
    )
    sub.add_argument("--limit", type=positive, help="maximum number of plays to print")
    return root


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    # did this so piping the default command still prints today's games without terminal controls.
    is_terminal = (
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and os.getenv("TERM") not in (None, "dumb")
    )
    args = parser().parse_args(argv or (["tui"] if is_terminal else ["today"]))
    try:
        args.run(args)
        return 0
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        # did this so piping a full season through head exits without a traceback.
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        return 0
    except data.DataError as error:
        print(f"LeNbaCli: {error}", file=sys.stderr)
        return 1
    except (KeyError, IndexError, TypeError) as error:
        print(
            f"LeNbaCli: The data feed returned an unexpected format ({error}).",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    # added this so source runs can use .venv while the executable uses its bundled Python.
    if not getattr(sys, "frozen", False) and sys.prefix == sys.base_prefix:
        python = Path(__file__).resolve().with_name(".venv") / "bin" / "python"
        if python.is_file():
            os.execv(str(python), [str(python), *sys.argv])
    sys.exit(main())
