"""Load and cache the data shown in the dashboard."""

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from queue import Empty, Queue
from threading import Lock, Thread
from types import SimpleNamespace

import basketball_records
import nba_data as data

GAME_VIEWS = {"games", "season"}
SEASON_VIEWS = {"season", "teams", "players"}
TIMELINE_DAYS = 7


# added this here so the dashboard and its background worker share the same view and page types.
@dataclass(frozen=True)
class View:
    name: str = "games"
    day: date = None
    year: int = None
    query: str = ""
    game_id: str = ""
    entity_id: str = ""
    matchup: "Game" = None
    tab: str = ""


@dataclass(frozen=True)
class Game:
    id: str
    day: str
    away: str
    home: str
    away_code: str
    home_code: str
    score: str
    status: str
    state: str
    venue: str
    away_id: str
    home_id: str
    season: int
    phase: int
    opening_night: bool = False
    first_teams: tuple = ()
    playoff_round: int = 0
    playoff_side: str = ""


@dataclass
class Page:
    games: tuple = ()
    lines: tuple = ()
    year: int = None
    state: str = ""
    matchup: Game = None
    plays: tuple = ()
    stats: dict = None
    years: tuple = ()
    rosters: tuple = ()
    first_day: date = None
    last_day: date = None
    profile_name: str = ""
    profile_teams: tuple = ()
    profile_team_label: str = ""
    source: str = ""
    series: tuple = ()
    targets: tuple = ()
    current_year: int = None


class Feed:
    def __init__(self, season_games, game_row, reports, stat_sources):
        self.season_games = season_games
        self.game_row = game_row
        self.reports = reports
        self.stat_sources = stat_sources
        self.players = {}
        self.summaries = {}
        self.months = {}
        self.months_lock = Lock()
        self.seasons = {}
        self.openers = {}
        self.current_year = None
        self.tasks = Queue()
        self.results = Queue()
        # added a worker so a slow feed never blocks the keyboard or screen resize.
        Thread(target=self.work, daemon=True).start()

    def request(self, token, view, force=False):
        # did this so fast navigation only queues the latest view behind an active fetch.
        try:
            self.tasks.get_nowait()
        except Empty:
            pass
        self.tasks.put((token, view, force))

    def work(self):
        while True:
            token, view, force = self.tasks.get()
            try:
                self.results.put((token, self.load(view, force), ""))
            except data.DataError as error:
                self.results.put((token, None, str(error)))
            except (KeyError, IndexError, TypeError, ValueError) as error:
                self.results.put(
                    (
                        token,
                        None,
                        f"The data feed returned an unexpected format ({error}).",
                    )
                )

    def load(self, view, force=False):
        year = view.year
        if view.name == "games" and view.tab not in ("playoffs", "preseason"):
            return self.timeline(view.day, force)
        if view.name in GAME_VIEWS or view.name == "bracket":
            current = self.league_year()
            if view.name == "season":
                # did this at the data boundary as well so History never returns the current season.
                year = min(year or current - 1, current - 1)
                if view.tab == "awards":
                    return self.season_awards(year, current)
            elif view.name == "games":
                year = current
            else:
                year = year or current
            bracket = view.name == "bracket" or view.tab == "brackets"
            # added this so historical brackets only fetch the schedule if the bracket feed needs it.
            historical = bracket and year < current
            events = None if historical else self.season_events(year, force)
            if year == current and (bracket or view.tab in ("preseason", "playoffs")):
                events = self.refresh_phase_scores(events, 1 if view.tab == "preseason" else 3)
            if bracket:
                def load_events():
                    return self.season_events(year, force)

                series, source = data.playoff_bracket(
                    year, load_events if historical else events, current=current
                )
                if not source:
                    source = self.game_source(
                        self.season_events(year, False) if historical else events
                    )
                return Page(year=year, series=series, source=source, current_year=current)
            markers = {}
            rounds = {}
            if view.tab in ("playoffs", "preseason"):
                phase = 3 if view.tab == "playoffs" else 1
                events = [
                    event
                    for event in events
                    if (event.get("season") or {}).get("type") == phase
                ]
                if phase == 3:
                    rounds = data.playoff_rounds(events)
            else:
                markers, _ = data.opening_games(events)
                rounds = data.playoff_rounds(events)
            # added this so each game only needs one matchup lookup for its markers.
            games = []
            for event in events:
                key = data.matchup_key(event) if markers or rounds else None
                games.append(self.game(event, markers.get(key), rounds.get(key)))
            return Page(
                games=tuple(games),
                year=year,
                source=self.game_source(events),
                current_year=current,
            )
        if view.name in SEASON_VIEWS or view.name == "team":
            year = year or data.season_year()
        if view.name in self.stat_sources:
            stats = self.stat_sources[view.name](year)
            return Page(
                year=year,
                stats=stats,
                source=stats.get("source", "ESPN"),
                current_year=year if view.year is None else None,
            )

        if view.name == "team" and view.tab == "roster":
            team = (
                {"id": view.entity_id, "displayName": view.query}
                if view.entity_id
                else data.find_team(view.query)
            )
            players = data.team_roster(team["id"], year, team["displayName"])
            lines = [
                f"{data.season_label(year)} team roster",
                "",
                "  #  POS     PLAYER",
            ]
            targets = []
            for player in players:
                targets.append((len(lines), player.profile_id, player.name))
                lines.append(
                    f"{player.number:>3}  {player.position[:7]:<7} {player.name}"
                )
            if not players:
                lines.append("No roster is listed for this season.")
            return Page(
                year=year,
                lines=tuple(lines),
                targets=tuple(targets),
                profile_name=team["displayName"],
                profile_teams=(team,),
            )

        if view.name == "rosters":
            game = view.matchup
            # added this so rosters load from each team even when the game has no box score yet.
            teams = ((game.away, game.away_id), (game.home, game.home_id))

            def load_roster(team):
                name, team_id = team
                try:
                    return name, data.team_roster(team_id, game.season, name), ""
                except data.DataError as error:
                    return name, (), str(error)

            with ThreadPoolExecutor(max_workers=2) as pool:
                rosters = tuple(pool.map(load_roster, teams))
            return Page(matchup=game, rosters=rosters)

        game = view.matchup
        matchup = (game.day, game.away_id, game.home_id) if game else None
        if view.name == "team_stats":
            summary, event = self.game_summary(
                view.game_id, matchup=matchup, force=force
            )
            game = self.game(event)
            _, _, rows = data.game_team_stats(summary, event)
            lines = [
                f"NBA · Team stats · {game.away_code} {game.score} {game.home_code}",
                "",
            ]
            if rows:
                stat_w = max(len("STAT"), *(len(label) for label, _, _ in rows))
                val_w = max(
                    len(game.away_code),
                    len(game.home_code),
                    6,
                    *(max(len(a), len(h)) for _, a, h in rows),
                )
                lines.append(
                    f"{'STAT':<{stat_w}}  {game.away_code:>{val_w}}  {game.home_code:>{val_w}}"
                )
                lines.append(f"{'─' * stat_w}  {'─' * val_w}  {'─' * val_w}")
                for label, away_val, home_val in rows:
                    lines.append(
                        f"{label:<{stat_w}}  {away_val:>{val_w}}  {home_val:>{val_w}}"
                    )
            else:
                lines.append("Team stats are unavailable for this game.")
            return Page(
                lines=tuple(lines),
                year=game.season,
                state=game.state,
                matchup=game,
                source=event.get("source", "ESPN"),
            )
        if view.name == "plays":
            summary, event = self.game_summary(
                view.game_id, plays=True, matchup=matchup, force=force
            )
            game = self.game(event)
            return Page(
                state=game.state,
                matchup=game,
                plays=data.play_log(summary, event),
                source=event.get("source", "ESPN"),
            )

        lines = []
        args = SimpleNamespace(
            season=year,
            conference=None,
            limit=50,
            min_games=1,
            stat="pts",
            name=[view.query],
            game_id=view.game_id,
            entity_id=view.entity_id,
            matchup=matchup,
        )
        if view.name == "player":
            return self.load_player(view, args, force)
        if view.name == "box":
            targets = []

            def add_box_line(line, target=None):
                for part in line.split("\n"):
                    if target is not None:
                        targets.append((len(lines), *target))
                    lines.append(part)

            summary_data = self.game_summary(
                view.game_id, matchup=matchup, force=force
            )
            result = self.reports["box"](
                args, write=add_box_line, selectable=True, summary_data=summary_data
            )
            game = self.game(result)
            return Page(
                lines=tuple(lines),
                targets=tuple(targets),
                year=game.season,
                state=game.state,
                matchup=game,
                source=result.get("source", "ESPN"),
            )
        result = self.reports[view.name](
            args, write=lambda line: lines.extend(line.split("\n"))
        )
        name = result.get("displayName") or result.get("name") or view.query
        return Page(
            lines=tuple(lines), year=year, profile_name=name, profile_teams=(result,)
        )

    def league_year(self):
        if self.current_year is None:
            try:
                self.current_year = data.season_year()
            except (data.DataError, IndexError, KeyError, TypeError):
                return data.calendar_season_year()
        return self.current_year

    def game_summary(self, game_id, *, plays=False, matchup=None, force=False):
        key = str(game_id)
        if not force and key in self.summaries:
            stamp, has_plays, summary, event = self.summaries[key]
            if not plays or has_plays:
                ttl = 15 if data.game_status(event)["state"] == "in" else 300
                if time.monotonic() - stamp < ttl:
                    return summary, event
        summary, event = data.game_summary(game_id, plays=plays, matchup=matchup)
        if key not in self.summaries and len(self.summaries) >= 12:
            del self.summaries[next(iter(self.summaries))]
        self.summaries[key] = (
            time.monotonic(),
            plays or bool(summary.get("plays")),
            summary,
            event,
        )
        return summary, event

    def season_events(self, year, force):
        # added this so History and the current-season playoffs can reuse their season data when opening a bracket.
        stamp, events = self.seasons.get(year, (0, ()))
        ttl = 3600 if year < data.calendar_season_year() else 120
        if not events or force or time.monotonic() - stamp >= ttl:
            events = self.season_games(year, "season")
            self.seasons[year] = (time.monotonic(), events)
            if len(self.seasons) > 6:
                del self.seasons[next(iter(self.seasons))]
        return events

    def season_awards(self, year, current):
        lines = [f"NBA · {data.season_label(year)} award winners", ""]
        targets = []
        for award, name, slug in basketball_records.award_winners(year):
            targets.append((len(lines), f"bref:{slug}", name))
            lines.append(f"{name:<25}  {award}")
        if not targets:
            lines.append("No award winners are listed for this season.")
        return Page(
            year=year,
            lines=tuple(lines),
            targets=tuple(targets),
            source="Basketball Reference",
            current_year=current,
        )

    def refresh_phase_scores(self, events, phase):
        today = data.now().date()
        yesterday = today - timedelta(days=1)
        games = {data.matchup_key(event): event for event in events}
        # added this so preseason and playoff scores can refresh without downloading the whole season again.
        nearby = [
            day
            for day in (yesterday, today)
            if any(
                (event.get("season") or {}).get("type") == phase
                and data.eastern(event["date"]).date() == day
                for event in events
            )
        ]
        def load_day(day):
            try:
                return data.scoreboard(day)
            except data.DataError:
                return None

        if len(nearby) > 1:
            with ThreadPoolExecutor(max_workers=len(nearby)) as pool:
                payloads = list(pool.map(load_day, nearby))
        else:
            payloads = [load_day(day) for day in nearby]
        for payload in payloads:
            if not payload:
                continue
            for event in payload["events"]:
                key = data.matchup_key(event)
                scheduled = games.get(key)
                if (
                    scheduled is None
                    or (scheduled.get("season") or {}).get("type") != phase
                ):
                    continue
                competition = event["competitions"][0]
                notes = competition.get("notes") or scheduled["competitions"][0].get(
                    "notes", ()
                )
                games[key] = {
                    **event,
                    "season": scheduled["season"],
                    "competitions": [{**competition, "notes": notes}],
                }
        return games.values()

    def timeline(self, anchor, force):
        today = data.now().date()
        focus = anchor or today
        first = date.fromordinal(
            max(date.min.toordinal(), focus.toordinal() - TIMELINE_DAYS)
        )
        last = date.fromordinal(
            min(date.max.toordinal(), focus.toordinal() + TIMELINE_DAYS)
        )
        # the two-week window can only cover one or two months.
        keys = list(dict.fromkeys(((first.year, first.month), (last.year, last.month))))
        include_live = first <= today <= last
        live_days = (today - timedelta(days=1), today) if include_live else ()
        games = {}
        # added this so scrolling can reuse nearby dates without loading the whole season.
        with ThreadPoolExecutor(max_workers=max(1, len(keys) + len(live_days))) as pool:
            month_futures = [pool.submit(self.month_events, key, force) for key in keys]
            live_futures = [pool.submit(data.scoreboard, day) for day in live_days]
            for future in month_futures:
                events = future.result()
                games.update((data.matchup_key(event), event) for event in events)
            for future in live_futures:
                payload = future.result()
                # added this so the same matchup isn't shown twice when the feeds use different game IDs.
                games.update(
                    (data.matchup_key(event), event) for event in payload["events"]
                )
                leagues = payload.get("leagues") or ()
                if leagues:
                    self.current_year = (leagues[0].get("season") or {}).get(
                        "year"
                    ) or self.current_year

        dated = [(data.eastern(event["date"]), event) for event in games.values()]
        dated.sort(key=lambda item: item[0])
        visible = [event for starts, event in dated if first <= starts.date() <= last]
        markers = {}
        for year in {
            (event.get("season") or {}).get("year")
            for event in visible
            if (event.get("season") or {}).get("type") == 2
        } - {None}:
            try:
                markers.update(self.opening_markers(year, last, force))
            except data.DataError:
                # did this so an unavailable opening-month feed doesn't hide the games already loaded.
                pass
        return Page(
            games=tuple(
                self.game(event, markers.get(data.matchup_key(event)))
                for event in visible
            ),
            first_day=first,
            last_day=last,
            source=self.game_source(visible),
            current_year=self.current_year,
        )

    def month_events(self, key, force=False):
        with self.months_lock:
            cached = self.months.get(key)
        if not force and cached is not None and time.monotonic() - cached[0] < 120:
            return cached[1]
        events = data.month_games(*key)
        with self.months_lock:
            if key not in self.months and len(self.months) >= 8:
                del self.months[next(iter(self.months))]
            self.months[key] = (time.monotonic(), events)
        return events

    def opening_markers(self, year, last_day, force):
        last_month = (last_day.year, last_day.month)
        if not force and year in self.openers:
            stamp, covered, complete, markers = self.openers[year]
            if time.monotonic() - stamp < 600 and (complete or covered >= last_month):
                return markers
        # the regular season can start late, so search in order and stop once every current franchise has an opener.
        if year < 2005:
            return data.opening_games(self.season_events(year, force))[0]
        events = []
        markers, count = {}, 0
        for key in [(year - 1, month) for month in range(9, 13)] + [
            (year, month) for month in range(1, 11)
        ]:
            if key > last_month:
                break
            events.extend(
                event
                for event in self.month_events(key, force)
                if (event.get("season") or {}).get("year") == year
            )
            markers, count = data.opening_games(events)
            if count >= 30:
                break
        self.openers[year] = (time.monotonic(), last_month, count >= 30, markers)
        if len(self.openers) > 6:
            del self.openers[next(iter(self.openers))]
        return markers

    def game_source(self, events):
        return " / ".join(sorted({event.get("source", "ESPN") for event in events}))

    def load_player(self, view, args, force):
        key = view.entity_id or view.query
        # added this because ESPN sends every season together, so switching the year can reuse that profile.
        cached = self.players.get(key)
        if force or cached is None or time.monotonic() >= cached[0]:
            athlete_id = view.entity_id or data.find_player(view.query)
            profile = data.player_profile(athlete_id)
            if key not in self.players and len(self.players) >= 12:
                del self.players[next(iter(self.players))]
            cached = (time.monotonic() + 300, athlete_id, profile)
            self.players[key] = cached
        _, args.entity_id, profile = cached
        averages = data.regular_averages(profile[1])
        playoffs = data.playoff_averages(profile[1])
        years = tuple(
            sorted(
                {
                    entry["season"]["year"]
                    for category in (averages, playoffs)
                    for entry in category.get("statistics", ())
                },
                reverse=True,
            )
        )
        lines = []
        self.reports["player"](args, write=lines.append, profile=profile)
        athlete, stats, _ = profile
        label, teams = data.player_teams(athlete, stats, view.year)
        return Page(
            lines=tuple(lines),
            year=view.year,
            years=years,
            profile_name=athlete["displayName"],
            profile_teams=teams,
            profile_team_label=label,
            source=stats.get("record_source", "ESPN"),
        )

    def stat_lines(self, name, page, sort, descending, query):
        lines = []
        targets = []
        args = SimpleNamespace(
            season=page.year,
            conference=None,
            limit=None,
            min_games=1,
            stat=sort,
            sort=sort,
            descending=descending,
            filter=query,
            include_missing=True,
        )

        def add_line(line, target=None):
            if target is not None:
                targets.append((len(lines), *target))
            lines.append(line)

        self.reports[name](args, write=add_line, payload=page.stats, selectable=True)
        return tuple(lines), targets

    def game(self, event, opening=None, playoff=None):
        day, away, home, score, status, game_id = self.game_row(event)
        competition = event["competitions"][0]
        teams = {
            side["homeAway"]: (side.get("team") or {})
            for side in competition["competitors"]
        }
        visitor, host = teams.get("away", {}), teams.get("home", {})
        opening_night, first_teams = opening or (False, ())
        playoff_round, playoff_side = playoff or (0, "")
        return Game(
            game_id,
            day,
            away,
            home,
            visitor.get("abbreviation") or away,
            host.get("abbreviation") or home,
            score,
            status,
            data.game_status(event)["state"],
            (competition.get("venue") or {}).get("fullName", ""),
            visitor.get("id"),
            host.get("id"),
            (event.get("season") or {}).get("year"),
            (event.get("season") or {}).get("type"),
            opening_night,
            first_teams,
            playoff_round,
            playoff_side,
        )
