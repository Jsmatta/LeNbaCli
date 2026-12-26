"""Keyboard-driven NBA dashboard for a terminal."""

import curses
import os
import re
import time
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import groupby
from queue import Empty
from textwrap import wrap

import nba_data as data
import nba_sources
from nba_tui_feed import GAME_VIEWS, SEASON_VIEWS, Feed, Page, View
from nba_tui_reports import bracket_lines, roster_lines

VIEWS = {
    "1": ("games", "Games"),
    "2": ("teams", "Teams"),
    "3": ("players", "Players"),
    "4": ("season", "History"),
}
PROFILE_VIEWS = {"team", "player"}
DETAIL_TABS = {
    "rosters": "Rosters",
    "team_stats": "Team stats",
    "plays": "Play-by-play",
    "box": "Player stats",
}
TEAM_TABS = {"stats": "Stats", "roster": "Roster"}
HISTORY_TABS = ("", "playoffs", "brackets", "awards")
HISTORY_TAB_LABELS = {
    "": "Season",
    "playoffs": "Playoffs",
    "brackets": "Brackets",
    "awards": "Awards",
}
LABELS = (
    dict(VIEWS.values())
    | {"team": "Team stats", "player": "Player profile", "bracket": "Playoff bracket"}
    | DETAIL_TABS
)
ENTER = ("\n", "\r", curses.KEY_ENTER)
BACKSPACE = (curses.KEY_BACKSPACE, "\b", "\x7f")
SCROLL_UP = getattr(curses, "BUTTON4_PRESSED", 0)
SCROLL_DOWN = getattr(curses, "BUTTON5_PRESSED", 0)
CLICK = curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED

TEXT = 1
BORDER = 2
ACCENT = 3
ACTIVE = 4
LIVE = 5
DIM = 6
SILVER = 7
PURPLE = 8

TEAM_INITIALS = {
    "ATL": "AH",
    "BOS": "BC",
    "BKN": "BN",
    "CHA": "CH",
    "CHI": "CB",
    "CLE": "CC",
    "DAL": "DM",
    "DEN": "DN",
    "DET": "DP",
    "GS": "GW",
    "HOU": "HR",
    "IND": "IP",
    "LAC": "LC",
    "LAL": "LL",
    "MEM": "MG",
    "MIA": "MH",
    "MIL": "MB",
    "MIN": "MT",
    "NO": "NP",
    "NY": "NK",
    "OKC": "OT",
    "ORL": "OM",
    "PHI": "PS",
    "PHX": "PH",
    "POR": "PT",
    "SA": "SS",
    "SAC": "SK",
    "TOR": "TR",
    "UTAH": "UJ",
    "WSH": "WW",
}
TEAM_COLORS = {
    "ATL": (196, 220),
    "BOS": (28, 255),
    "BKN": (255, 245),
    "CHA": (30, 54),
    "CHI": (196, 255),
    "CLE": (95, 220),
    "DAL": (24, 250),
    "DEN": (17, 220),
    "DET": (25, 196),
    "GS": (25, 220),
    "HOU": (160, 255),
    "IND": (17, 220),
    "LAC": (196, 25),
    "LAL": (54, 220),
    "MEM": (17, 67),
    "MIA": (124, 214),
    "MIL": (22, 230),
    "MIN": (24, 112),
    "NO": (17, 220),
    "NY": (32, 208),
    "OKC": (32, 202),
    "ORL": (32, 255),
    "PHI": (32, 196),
    "PHX": (54, 208),
    "POR": (160, 255),
    "SA": (250, 238),
    "SAC": (54, 250),
    "TOR": (161, 238),
    "UTAH": (54, 220),
    "WSH": (17, 160),
}
TEAM_INITIAL_WIDTH = 6

PLAYOFF_ROUNDS = {
    1: "First Round",
    2: "Conference Semifinals",
    3: "Conference Finals",
    4: "NBA Finals",
    5: "Other Playoff Games",
}
PLAYOFF_ROUNDS_SHORT = {
    1: "First Round",
    2: "Semifinals",
    3: "Conf. Finals",
    4: "★ NBA Finals ★",
    5: "Playoffs",
}
BIG_FONT = {
    "A": ("▄▀█", "█▀█", "▀ ▀"),
    "B": ("█▀▄", "█▀▄", "▀▀ "),
    "C": ("█▀▀", "█  ", "▀▀▀"),
    "D": ("█▀▄", "█ █", "▀▀ "),
    "E": ("█▀▀", "█▀▀", "▀▀▀"),
    "F": ("█▀▀", "█▀▀", "▀  "),
    "G": ("█▀▀", "█ █", "▀▀▀"),
    "H": ("█ █", "█▀█", "▀ ▀"),
    "I": ("▀█▀", " █ ", "▀▀▀"),
    "J": ("  █", "█ █", "▀▀▀"),
    "K": ("█▄▀", "█▀▄", "▀ ▀"),
    "L": ("█  ", "█  ", "▀▀▀"),
    "M": ("█▄ ▄█", "█ ▀ █", "▀   ▀"),
    "N": ("█▄ █", "█ ▀█", "▀  ▀"),
    "O": ("█▀█", "█ █", "▀▀▀"),
    "P": ("█▀█", "█▀▀", "▀  "),
    "Q": ("█▀█", "█▄█", "▀▀▄"),
    "R": ("█▀█", "█▀▄", "▀ ▀"),
    "S": ("█▀▀", "▀▀█", "▀▀▀"),
    "T": ("▀█▀", " █ ", " ▀ "),
    "U": ("█ █", "█ █", "▀▀▀"),
    "V": ("█ █", "█ █", " ▀ "),
    "W": ("█   █", "█ █ █", " ▀ ▀ "),
    "X": ("▀▄▀", " █ ", "▀ ▀"),
    "Y": ("█ █", " █ ", " ▀ "),
    "Z": ("▀▀█", "▄▀ ", "▀▀▀"),
    "0": ("█▀█", "█ █", "▀▀▀"),
    "1": ("▄█ ", " █ ", "▀▀▀"),
    "2": ("▀▀█", "▄▀▀", "▀▀▀"),
    "3": ("▀▀█", " ▀█", "▀▀▀"),
    "4": ("█ █", "▀▀█", "  ▀"),
    "5": ("█▀▀", "▀▀█", "▀▀▀"),
    "6": ("█▀▀", "█▀█", "▀▀▀"),
    "7": ("▀▀█", " █ ", " ▀ "),
    "8": ("█▀█", "█▀█", "▀▀▀"),
    "9": ("█▀█", "▀▀█", "▀▀▀"),
    " ": ("  ", "  ", "  "),
}


def big_letters(text, max_width):
    def render_word(word):
        glyphs = [BIG_FONT.get(ch, BIG_FONT[" "]) for ch in word.upper()]
        return [" ".join(glyph[row] for glyph in glyphs) for row in range(3)]

    words = text.upper().split()
    if not words:
        return []
    lines = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        if len(render_word(candidate)[0]) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    rendered = []
    for index, line in enumerate(lines):
        block = render_word(line)
        if len(block[0]) > max_width:
            rendered.append(" ".join(line)[:max_width])
        else:
            rendered.extend(block)
        if index < len(lines) - 1:
            rendered.append("")
    return rendered


def finals_winner(games):
    finals = [game for game in games if game.playoff_round == 4]
    if not finals:
        return ""
    wins = {}
    names = {}
    for game in finals:
        if game.state != "post":
            continue
        parts = re.split(r"[–-]", game.score.strip())
        if len(parts) != 2 or not (
            parts[0].strip().isdigit() and parts[1].strip().isdigit()
        ):
            continue
        away_score, home_score = int(parts[0].strip()), int(parts[1].strip())
        if away_score == home_score:
            continue
        names[game.away_code] = game.away
        names[game.home_code] = game.home
        winner = game.away_code if away_score > home_score else game.home_code
        wins[winner] = wins.get(winner, 0) + 1
    if not wins:
        return ""
    champ, champ_wins = max(wins.items(), key=lambda item: item[1])
    all_final = all(game.state == "post" for game in finals)
    if champ_wins >= 4 or (
        all_final and len(wins) <= 2 and champ_wins > min(wins.values(), default=0)
    ):
        return names.get(champ, champ)
    return ""


def cowsay_champion(winner, width):
    if not winner or width < 24:
        return ()
    max_inner = width - 4
    body = ["★ NBA FINALS CHAMPION ★", "", *big_letters(winner, max_inner)]
    inner = min(max_inner, max(len(line) for line in body))
    bubble = [" " + "_" * (inner + 2)]
    for index, line in enumerate(body):
        padded = line[:inner].center(inner)
        if len(body) == 1:
            bubble.append(f"< {padded} >")
        elif index == 0:
            bubble.append(f"/ {padded} \\")
        elif index == len(body) - 1:
            bubble.append(f"\\ {padded} /")
        else:
            bubble.append(f"| {padded} |")
    bubble.append(" " + "-" * (inner + 2))
    cow = (
        "        \\   ^__^",
        "         \\  (oo)\\_______",
        "            (__)\\       )\\/\\",
        "                ||----w |",
        "                ||     ||",
    )
    pad = max(0, (width - (inner + 4)) // 2)
    cow_pad = max(0, min(width - 29, pad + max(0, inner // 3 - 4)))
    return tuple(
        [
            *((" " * pad + line, True) for line in bubble),
            *((" " * cow_pad + line, False) for line in cow),
        ]
    )


@dataclass
class Picker:
    kind: str
    options: list
    index: int
    descending: bool = False
    year_text: str = ""


class Screen:
    def __init__(self, window):
        self.window = window
        self.colors = curses.has_colors() and "NO_COLOR" not in os.environ
        self.team_pairs = {}
        if self.colors:
            curses.start_color()
            try:
                # added this so curses inherits the terminal background, including its transparency.
                curses.use_default_colors()
            except curses.error:
                self.colors = False
        if not self.colors:
            return

        rich = (-1, 60, 183, 183, 215, 103, 252, 135)
        basic = (-1, 4, 5, 5, 3, 6, 7, 5)
        palette = rich if curses.COLORS >= 256 else basic
        for index, foreground in enumerate(palette, 1):
            curses.init_pair(index, foreground, -1)

    def team_pair(self, xterm_color):
        if not self.colors or curses.COLORS < 256 or not xterm_color:
            return TEXT
        pair = self.team_pairs.get(xterm_color)
        if pair is None:
            next_id = PURPLE + 1 + len(self.team_pairs)
            if next_id >= curses.COLOR_PAIRS:
                return TEXT
            try:
                curses.init_pair(next_id, xterm_color, -1)
            except curses.error:
                return TEXT
            pair = self.team_pairs[xterm_color] = next_id
        return pair

    def team_code(self, code, team_id=None):
        code = (code or "").upper()
        if code in TEAM_INITIALS:
            return code
        return nba_sources.team_ids().get(str(team_id), "")

    def draw_team_initials(self, y, x, code):
        initials = TEAM_INITIALS.get(code)
        colors = TEAM_COLORS.get(code)
        if not initials or not colors:
            return
        for index, initial in enumerate(initials):
            glyph = BIG_FONT[initial]
            for row_i, row in enumerate(glyph):
                self.put(
                    y + row_i,
                    x + index * 3,
                    row,
                    self.team_pair(colors[index]),
                    True,
                )

    def put(self, y, x, text, tone=TEXT, bold=False, width=None):
        if y < 0 or y >= self.height or x >= self.width - 1:
            return
        room = self.width - x - 1
        room = min(room, width) if width is not None else room
        if room <= 0:
            return
        # did this so ordinary labels can go straight to curses without a Python loop.
        text = str(text)
        if text and not text.isprintable():
            text = "".join(character for character in text if character.isprintable())
        attr = curses.color_pair(tone) if self.colors else 0
        if bold or tone == ACTIVE:
            attr |= curses.A_BOLD
        try:
            self.window.addstr(y, x, text[:room], attr)
        except curses.error:
            # added this because a terminal can resize between measuring and drawing.
            pass

    def frame(self, y, x, height, width, title):
        self.put(y, x, "╭" + "─" * (width - 2) + "╮", BORDER)
        self.put(y + height - 1, x, "╰" + "─" * (width - 2) + "╯", BORDER)
        for row in range(y + 1, y + height - 1):
            self.put(row, x, "│", BORDER)
            self.put(row, x + width - 1, "│", BORDER)
        self.put(y, x + 2, f" {title} ", DIM, width=width - 4)

    def playoff_frame(self, y, x, height, width, title, *, finals=False):
        # added this so both playoff frames use the same border layout.
        top_left, top_right, bottom_left, bottom_right, bar, side, mark = (
            "╔╗╚╝═║✦" if finals else "╭╮╰╯─│◇"
        )
        tone = SILVER if finals else PURPLE
        inner = max(0, width - 2)
        rule = bar + mark + bar * (inner - 4) + mark + bar if inner >= 6 else bar * inner
        self.put(y, x, top_left + rule + top_right, tone)
        self.put(y + height - 1, x, bottom_left + rule + bottom_right, tone)
        for row in range(y + 1, y + height - 1):
            self.put(row, x, side, tone)
            self.put(row, x + width - 1, side, tone)
        self.put(y, x + 3, f" {title} ", tone, finals, width=width - 6)

    @staticmethod
    def finals_rule(width, left, right):
        inner = width - 2
        if inner <= 0:
            return ""
        if inner < 12:
            return left + "═" * inner + right
        if inner >= 28:
            outer = 3
            wing = max(2, (inner - 2 * outer - 4) // 4)
            center = inner - 2 * outer - 2 * wing - 4
            fill = (
                "═" * outer
                + "✦"
                + "═" * wing
                + "◈"
                + "═" * center
                + "◈"
                + "═" * wing
                + "✦"
                + "═" * outer
            )
        else:
            outer = 2
            center = inner - 2 * outer - 2
            fill = "═" * outer + "✦" + "═" * center + "✦" + "═" * outer
        return left + fill + right

    def start(self, size):
        self.height, self.width = size
        self.window.erase()


class Dashboard:
    def __init__(self, screen, feed, refresh, stat_sorts):
        self.screen = screen
        self.feed = feed
        self.refresh = refresh
        self.stat_sorts = stat_sorts
        self.sorts = {"teams": ("seed", False), "players": ("pts", True)}
        self.filters = {}
        self.season = self.current_season = None
        self.view = View()
        self.history = []
        self.focus_day = data.now().date()
        self.focus_direction = 1
        self.live_only = False
        self.finals_only = False
        self.playoffs_only = False
        self.reverse_games = False
        self.pending_selection = ""
        self.page = None
        self.games = self.lines = ()
        self.targets = ()
        self.cache = {}
        self.token = 0
        self.loading = False
        self.last_update = None
        self.next_update = 0
        self.error = ""
        self.selected = 0
        self.offset = 0
        self.column = 0
        self.prompt = None
        self.query = ""
        self.picker = None
        self.prompt_error = ""
        self.game_hits = {}
        self.live_hit = None
        self.season_hits = {}
        self.team_hits = {}
        self.target_hits = {}
        self.report_rows = 1
        self.formatted_report = None

    def request(self, force=False):
        self.token += 1
        self.loading = True
        self.feed.request(self.token, self.view, force)

    def open(self, view, selection="", focus_day=None, direction=1):
        self.view = view
        if view.name == "games":
            self.focus_day = focus_day or view.day or data.now().date()
            self.focus_direction = direction
        self.selected = self.offset = self.column = 0
        self.error = ""
        self.pending_selection = selection
        cached = self.cache.get(view)
        self.page, self.last_update = cached if cached else (None, None)
        self.update_content()
        self.restore_selection(selection)
        if view.name == "games" and not selection:
            self.offset = self.selected
        self.request()

    def drill_down(self, view, selection=None):
        # added this so going back follows the full path from a team to its roster and player.
        identity = self.selection_id() if selection is None else selection
        self.history.append((self.view, identity, self.focus_day))
        self.open(view)

    def is_playoffs_view(self):
        return self.view.tab == "playoffs" or (
            self.view.name == "season" and self.playoffs_only
        )

    def update_content(self):
        page = self.page or Page()
        name = self.view.name
        query = self.filters.get(name, "")
        games = [
            game
            for game in page.games
            if (game.phase != 1 or self.view.tab == "preseason")
            and (name != "games" or not self.live_only or game.state == "in")
            and (name != "games" or not self.finals_only or game.state == "post")
            and (name != "season" or not self.playoffs_only or game.phase == 3)
            and data.matches_filter(
                query, game.away, game.home, game.away_code, game.home_code
            )
        ]
        if self.is_playoffs_view():
            # Group playoff games by round so each round has a clear start and end.
            games.sort(key=lambda game: (game.playoff_round or 5, game.day))
        if self.reverse_games:
            games.reverse()
        self.games = tuple(games)
        self.lines = page.lines
        self.targets = page.targets
        if page.stats is not None:
            sort, descending = self.sorts[name]
            try:
                self.lines, self.targets = self.feed.stat_lines(
                    name, page, sort, descending, query
                )
            except (KeyError, IndexError, TypeError, ValueError) as error:
                self.lines = (f"Could not display this table ({error}).",)

    def poll(self):
        changed = False
        while True:
            try:
                token, page, error = self.feed.results.get_nowait()
            except Empty:
                break
            if token != self.token:
                continue
            changed = True
            self.loading = False
            self.next_update = time.monotonic() + self.refresh_interval()
            self.error = error
            if page is None:
                continue
            # did this so refreshing keeps the same game, player, or team highlighted.
            current = self.selection_id() or self.pending_selection
            previous = self.page
            if (
                self.view.name == "plays"
                and self.page
                and 0 < self.offset < len(self.page.plays)
            ):
                # added this so new plays don't move the reader away from an older play.
                play_id = self.page.plays[self.offset].id
                self.offset = next(
                    (
                        index
                        for index, play in enumerate(page.plays)
                        if play.id == play_id
                    ),
                    min(self.offset, max(0, len(page.plays) - 1)),
                )
            self.page = page
            if page.current_year:
                self.current_season = page.current_year
            self.update_content()
            self.restore_selection(current)
            if self.view.name == "games" and previous is None and not current:
                # added this so today is the first visible date even when earlier games are already loaded.
                self.offset = self.selected
            self.pending_selection = ""
            self.last_update = data.now()
            self.cache[self.view] = (page, self.last_update)
            if len(self.cache) > 12:
                self.cache.pop(next(iter(self.cache)))
        if (
            self.realtime()
            and not self.loading
            and time.monotonic() >= self.next_update
        ):
            self.request()
            changed = True
        return changed

    def realtime(self):
        if self.view.name == "games" and self.view.tab not in ("playoffs", "preseason"):
            return self.page is None or (
                self.page.first_day <= data.now().date() <= self.page.last_day
            )
        if self.view.name == "games" and self.view.tab in ("playoffs", "preseason"):
            return True
        if self.view.name == "bracket":
            return self.view.year == self.current_year()
        return self.view.name in ("team_stats", "box", "plays") and (
            self.page is None or self.page.state in ("pre", "in")
        )

    def refresh_interval(self):
        return min(self.refresh, 10) if self.view.name == "plays" else self.refresh

    def selected_game(self):
        if self.selected < len(self.games):
            return self.games[self.selected]
        return None

    def selection_id(self):
        if self.selected < len(self.targets):
            return self.targets[self.selected][1]
        game = self.selected_game()
        return game.id if game else ""

    def restore_selection(self, identity):
        items = (
            [target[1] for target in self.targets]
            if self.targets
            else [game.id for game in self.games]
        )
        if identity in items:
            self.selected = items.index(identity)
        elif self.view.name == "games" and self.view.tab != "preseason" and self.games:
            anchor = self.focus_day.isoformat()
            # did this so days without games still land next to the chosen date in the timeline.
            if self.reverse_games:
                after = next(
                    (
                        index
                        for index, game in enumerate(self.games)
                        if game.day <= anchor
                    ),
                    len(items),
                )
                if (
                    self.focus_direction > 0
                    and after > 0
                    and (after == len(items) or self.games[after].day != anchor)
                ):
                    after -= 1
            else:
                after = next(
                    (
                        index
                        for index, game in enumerate(self.games)
                        if game.day >= anchor
                    ),
                    len(items),
                )
                if (
                    self.focus_direction < 0
                    and after > 0
                    and (after == len(items) or self.games[after].day != anchor)
                ):
                    after -= 1
            self.selected = min(after, len(items) - 1)
        else:
            self.selected = min(self.selected, max(0, len(items) - 1))

    def displayed_year(self):
        if self.view.name == "season":
            year = self.view.year or (self.page.year if self.page else None)
            return min(year or self.historical_limit(), self.historical_limit())
        return self.view.year or self.current_year()

    def current_year(self):
        return self.current_season or data.calendar_season_year()

    def historical_limit(self):
        return self.current_year() - 1

    def select_year(self, year):
        if self.view.name == "season" and (
            year is None or year > self.historical_limit()
        ):
            self.prompt_error = (
                "Choose a completed season. Current playoffs are in Games."
            )
            return False
        if (year is None and self.view.name == "player") or (
            year is not None and 1947 <= year <= 9998
        ):
            # did this so changing the year on a profile doesn't change the list you came from.
            if self.view.name in SEASON_VIEWS:
                self.season = year
            self.open(replace(self.view, year=year, day=None))
            return True
        return False

    def step_date(self, direction):
        if self.view.name == "games":
            if self.view.tab in ("playoffs", "preseason"):
                return
            try:
                self.select_date(self.focus_day + timedelta(days=direction), direction)
            except OverflowError:
                pass
        elif self.view.name in SEASON_VIEWS or self.view.name == "team":
            self.select_year(self.displayed_year() + direction)
        elif self.view.name == "player" and self.page and self.page.years:
            options = [None, *self.page.years]
            if self.view.year in options:
                index = options.index(self.view.year) - direction
                if 0 <= index < len(options):
                    self.select_year(options[index])

    def select_date(self, day, direction=1):
        self.live_only = False
        if (
            self.view.tab not in ("playoffs", "preseason")
            and self.page
            and self.page.first_day <= day <= self.page.last_day
        ):
            self.focus_day, self.focus_direction = day, direction
            self.update_content()
            self.restore_selection("")
            self.offset = self.selected
        else:
            self.open(View(day=day), focus_day=day, direction=direction)

    def toggle_live(self):
        self.live_only = not self.live_only
        self.finals_only = False
        if not self.live_only:
            self.select_date(data.now().date())
            return
        today = data.now().date()
        if (
            self.view.tab in ("playoffs", "preseason")
            or not self.page
            or not self.page.first_day <= today <= self.page.last_day
        ):
            self.open(View())
            return
        self.focus_day = today
        self.update_content()
        self.restore_selection("")
        self.offset = self.selected

    def toggle_finals(self):
        if self.view.tab in ("playoffs", "preseason"):
            return
        self.finals_only = not self.finals_only
        self.live_only = False
        self.update_content()
        self.restore_selection("")
        self.offset = self.selected

    def toggle_playoffs(self):
        if self.view.name == "games":
            tab = "" if self.view.tab == "playoffs" else "playoffs"
            self.live_only = self.finals_only = False
            self.open(replace(self.view, tab=tab), focus_day=self.focus_day)
            return
        if self.view.tab in ("awards", "preseason"):
            self.history_tab("")
            self.playoffs_only = True
            self.selected = self.offset = 0
            self.update_content()
            return
        self.playoffs_only = not self.playoffs_only
        self.selected = self.offset = 0
        self.update_content()

    def toggle_preseason(self):
        # did this so preseason is its own list and never mixes with live or playoff filters.
        tab = "" if self.view.tab == "preseason" else "preseason"
        self.live_only = self.finals_only = self.playoffs_only = False
        if self.view.name == "season":
            self.history_tab(tab)
        else:
            self.open(replace(self.view, tab=tab), focus_day=self.focus_day)

    def toggle_reverse(self):
        self.reverse_games = not self.reverse_games
        self.selected = self.offset = 0
        self.update_content()

    def open_bracket(self):
        year = (
            self.current_year() if self.view.name == "games" else self.displayed_year()
        )
        self.drill_down(View("bracket", year=year))

    def history_tab(self, tab):
        # did this so switching between History games and Awards keeps the same completed season.
        self.open(replace(self.view, year=self.displayed_year(), tab=tab))

    def open_picker(self, kind):
        self.prompt_error = ""
        if kind == "sort":
            name = self.view.name
            active, descending = self.sorts[name]
            options = list(self.stat_sorts[name])
            self.picker = Picker(kind, options, options.index(active), descending)
        elif self.view.name == "player":
            # added the career option beside the seasons the player actually appeared in.
            options = [None, *(self.page.years if self.page else ())]
            if self.view.year not in options:
                options.append(self.view.year)
            self.picker = Picker(kind, options, options.index(self.view.year))
        else:
            year = self.displayed_year()
            last = (
                self.historical_limit()
                if self.view.name == "season"
                else max(self.current_year(), year)
            )
            options = list(range(last, 1946, -1))
            self.picker = Picker(kind, options, options.index(year))

    def handle_picker(self, key):
        menu = self.picker
        if key in ("\x1b", "c"):
            self.picker = None
        elif key in (curses.KEY_UP, curses.KEY_DOWN):
            direction = -1 if key == curses.KEY_UP else 1
            menu.index = min(max(0, menu.index + direction), len(menu.options) - 1)
            menu.year_text = ""
            self.prompt_error = ""
            if menu.kind == "sort":
                menu.descending = self.stat_sorts[self.view.name][
                    menu.options[menu.index]
                ][1]
        elif menu.kind == "sort" and key in (curses.KEY_LEFT, curses.KEY_RIGHT):
            menu.descending = key == curses.KEY_RIGHT
        elif (
            menu.kind == "year"
            and isinstance(key, str)
            and key in "0123456789"
            and len(menu.year_text) < 4
        ):
            menu.year_text += key
            self.prompt_error = ""
        elif menu.kind == "year" and key in BACKSPACE:
            menu.year_text = menu.year_text[:-1]
            self.prompt_error = ""
        elif key in ENTER:
            choice = menu.options[menu.index]
            if menu.kind == "year":
                year = int(menu.year_text) if menu.year_text else choice
                if not self.select_year(year):
                    return
            else:
                self.sorts[self.view.name] = (choice, menu.descending)
                self.selected = self.offset = self.column = 0
                self.update_content()
            self.picker = None

    def submit_prompt(self):
        query = self.query.strip()
        if self.prompt == "filter":
            self.filters[self.view.name] = query
            self.selected = self.offset = self.column = 0
            self.update_content()
            if self.view.name == "games":
                self.restore_selection("")
                self.offset = self.selected
            self.prompt = None
        elif self.prompt == "date":
            try:
                day = date.fromisoformat(query)
                if day.isoformat() != query:
                    raise ValueError
            except ValueError:
                self.prompt_error = "Use a valid date in YYYY-MM-DD format."
                return
            self.select_date(day)
            self.prompt = None
        elif query:
            year = self.season if self.prompt == "team" else None
            self.drill_down(View(self.prompt, year=year, query=query))
            self.prompt = None

    def game_tabs(self):
        game = self.view.matchup
        return tuple(
            tab
            for tab in DETAIL_TABS
            if tab != "rosters" or (game and game.state == "pre")
        )

    def open_game(self, game, plays=False):
        # did this so opening an upcoming game lands on its rosters, and live/final games land on team stats.
        tab = "plays" if plays else ("rosters" if game.state == "pre" else "team_stats")
        self.drill_down(View(tab, game_id=game.id, matchup=game), selection=game.id)

    def team_tab(self, tab):
        if tab == (self.view.tab or "stats"):
            return
        team = (
            self.page.profile_teams[0] if self.page and self.page.profile_teams else {}
        )
        self.open(
            replace(
                self.view,
                tab=tab,
                query=team.get("displayName", self.view.query),
                entity_id=str(team.get("id") or self.view.entity_id),
                year=self.page.year if self.page else self.view.year,
            )
        )

    def open_target(self, index):
        self.selected = index
        _, entity_id, name = self.targets[index]
        kind = "team" if self.view.name == "teams" else "player"
        # added this so a roster player opens in the exact season already being viewed.
        self.drill_down(
            View(kind, year=self.page.year, query=name, entity_id=entity_id)
        )

    def handle_mouse(self):
        try:
            _, x, y, _, buttons = curses.getmouse()
        except curses.error:
            return
        if buttons & (SCROLL_UP | SCROLL_DOWN):
            self.scroll(curses.KEY_UP if buttons & SCROLL_UP else curses.KEY_DOWN)
            return
        if (
            self.live_hit
            and self.live_hit[0] == y
            and self.live_hit[1] <= x < self.live_hit[2]
            and buttons & CLICK
        ):
            self.toggle_live()
            return
        for action, (line, first, last) in self.season_hits.items():
            if y == line and first <= x < last and buttons & CLICK:
                if action.startswith("tab:"):
                    self.history_tab(action[4:])
                elif action == "year":
                    self.open_picker("year")
                elif action == "playoffs":
                    self.toggle_playoffs()
                elif action == "preseason":
                    self.toggle_preseason()
                elif action == "reverse":
                    self.toggle_reverse()
                elif action in ("awards", "games"):
                    self.history_tab("awards" if action == "awards" else "")
                else:
                    self.open_bracket()
                return
        for tab, (line, first, last) in self.team_hits.items():
            if y == line and first <= x < last and buttons & CLICK:
                if tab == "year":
                    self.open_picker("year")
                elif tab.startswith("game:"):
                    self.open(replace(self.view, name=tab[5:]))
                else:
                    self.team_tab(tab)
                return
        target = self.target_hits.get(y)
        if target and target[0] <= x < target[1] and buttons & CLICK:
            self.open_target(target[2])
            return
        hit = self.game_hits.get(y)
        if hit and hit[0] <= x < hit[1] and buttons & CLICK:
            self.open_game(hit[2])

    def handle(self, key):
        if self.picker:
            self.handle_picker(key)
            return True
        if self.prompt:
            if key == "\x1b":
                self.prompt = None
            elif key in ENTER:
                self.submit_prompt()
            elif key in BACKSPACE:
                self.query = self.query[:-1]
            elif key == "\x15":
                self.query = ""
            elif isinstance(key, str) and key.isprintable() and len(self.query) < 80:
                self.query += key
            return True

        if key in ("q", "Q"):
            return False
        if key in ("c", "\x1b", curses.KEY_BACKSPACE, "\x7f") and self.history:
            previous, selection, focus_day = self.history.pop()
            self.open(previous, selection=selection, focus_day=focus_day)
        elif key in ("c", "\x1b") and self.view.name == "season" and self.view.tab:
            self.history_tab("")
        elif key == "c" and self.view.name != "games":
            self.live_only = False
            self.open(View())
        elif isinstance(key, str) and key in VIEWS:
            name = VIEWS[key][0]
            year = self.season if name in SEASON_VIEWS else None
            if name == "games":
                self.live_only = False
                self.finals_only = False
            elif name == "season":
                self.playoffs_only = False
                year = min(year or self.historical_limit(), self.historical_limit())
            self.history.clear()
            self.open(View(name, year=year))
        elif key == "s" and self.view.name in self.sorts:
            self.open_picker("sort")
        elif key == "s" and self.view.name == "games":
            self.toggle_preseason()
        elif (
            key == "o"
            and self.view.name in GAME_VIEWS
            and self.view.tab not in ("awards", "brackets")
        ):
            self.toggle_reverse()
        elif key == "y" and (
            self.view.name in SEASON_VIEWS or self.view.name in PROFILE_VIEWS
        ):
            self.open_picker("year")
        elif key == "p" and self.view.name == "games":
            self.toggle_playoffs()
        elif key == "b" and self.view.name == "games":
            self.open_bracket()
        elif key in ("\t", curses.KEY_BTAB) and self.view.name == "season":
            step = -1 if key == curses.KEY_BTAB else 1
            current_index = (
                HISTORY_TABS.index(self.view.tab)
                if self.view.tab in HISTORY_TABS
                else 0
            )
            self.history_tab(HISTORY_TABS[(current_index + step) % len(HISTORY_TABS)])
        elif key == "d" and self.view.name == "games":
            self.prompt, self.query, self.prompt_error = "date", "", ""
        elif key == "a" and self.view.name == "games":
            self.live_only = self.finals_only = False
            self.open(View())
        elif key == "l" and self.view.name == "games":
            self.toggle_live()
        elif key == "x" and self.view.name == "games":
            self.toggle_finals()
        elif key == "f" and (
            (
                self.view.name in GAME_VIEWS
                and self.view.tab not in ("awards", "brackets")
            )
            or self.view.name in self.sorts
        ):
            self.prompt, self.query = "filter", self.filters.get(self.view.name, "")
        elif key in ("[", "]"):
            self.step_date(-1 if key == "[" else 1)
        elif key in (curses.KEY_LEFT, curses.KEY_RIGHT) and self.view.name == "games":
            self.step_date(-1 if key == curses.KEY_LEFT else 1)
        elif key in ("r", "R") and not self.loading:
            self.request(force=True)
        elif key == "p" or (key == "/" and self.view.name in ("players", "player")):
            self.prompt, self.query = "player", ""
        elif key == "t" or (key == "/" and self.view.name in ("teams", "team")):
            self.prompt, self.query = "team", ""
        elif key in ("\t", curses.KEY_BTAB) and self.view.name in DETAIL_TABS:
            tabs = self.game_tabs()
            step = -1 if key == curses.KEY_BTAB else 1
            tab = tabs[(tabs.index(self.view.name) + step) % len(tabs)]
            self.open(replace(self.view, name=tab))
        elif key == "\t" and self.view.name == "team":
            self.team_tab("stats" if self.view.tab == "roster" else "roster")
        elif key == curses.KEY_MOUSE:
            self.handle_mouse()
        elif (key in ENTER or key == "v") and self.selected_game():
            self.open_game(self.selected_game(), plays=key == "v")
        elif key in ENTER and self.targets:
            self.open_target(self.selected)
        elif key in (
            curses.KEY_UP,
            curses.KEY_DOWN,
            curses.KEY_PPAGE,
            curses.KEY_NPAGE,
            "j",
            "k",
        ):
            self.scroll(key)
        elif key in (curses.KEY_LEFT, curses.KEY_RIGHT) and self.lines:
            # added sideways scrolling so narrower terminals can show every stat column.
            viewport = self.screen.width - (17 if self.screen.width >= 84 else 0) - 9
            if self.targets:
                viewport -= 2
            last = max(0, max(map(len, self.lines)) - viewport)
            self.column = min(
                last, max(0, self.column + (12 if key == curses.KEY_RIGHT else -12))
            )
        return True

    def scroll(self, key):
        page = self.page or Page()
        step = max(1, self.screen.height - 11 - (2 if self.screen.width < 84 else 0))
        amount = {
            curses.KEY_PPAGE: -step,
            curses.KEY_NPAGE: step,
            curses.KEY_UP: -1,
            "k": -1,
        }.get(key, 1)
        if self.view.name in GAME_VIEWS and self.view.tab not in ("awards", "brackets"):
            if key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
                amount = (-1 if amount < 0 else 1) * max(1, step // 3)
            selected = min(max(0, self.selected + amount), max(0, len(self.games) - 1))
            if (
                self.view.name == "games"
                and self.view.tab not in ("playoffs", "preseason")
                and not self.live_only
            ):
                if self.games and selected != self.selected:
                    self.focus_day = date.fromisoformat(self.games[selected].day)
                elif self.page and self.view.year is None and not self.loading:
                    # did this so scrolling past either end can load earlier or later dates.
                    direction = -1 if amount < 0 else 1
                    edge = self.page.first_day if direction < 0 else self.page.last_day
                    try:
                        self.select_date(edge + timedelta(days=direction), direction)
                    except OverflowError:
                        pass
                    return
            self.selected = selected
        elif self.view.name == "plays":
            if key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
                amount = (-1 if amount < 0 else 1) * max(1, (self.report_rows - 2) // 2)
            self.offset = min(max(0, self.offset + amount), max(0, len(page.plays) - 1))
        elif self.targets:
            if key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
                amount = (-1 if amount < 0 else 1) * self.report_rows
            self.selected = min(max(0, self.selected + amount), len(self.targets) - 1)
        else:
            if key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
                amount = (-1 if amount < 0 else 1) * self.report_rows
            self.offset = min(
                max(0, self.offset + amount), max(0, len(self.lines) - self.report_rows)
            )

    def draw_reflowed_report(self, formatter, y, x, width, room):
        # added this so the same bracket or roster isn't formatted again on every redraw.
        cached = self.formatted_report
        if cached is None or cached[0] is not self.page or cached[1] != width:
            cached = self.formatted_report = (self.page, width, formatter(self.page, width))
        self.lines = cached[2]
        self.offset = min(self.offset, max(0, len(self.lines) - room))
        self.draw_report(y, x, width, room)

    def render(self, size):
        ui = self.screen
        self.game_hits.clear()
        self.live_hit = None
        self.season_hits.clear()
        self.team_hits.clear()
        self.target_hits.clear()
        ui.start(size)
        height, width = ui.height, ui.width
        if height < 14 or width < 46:
            ui.put(1, 2, "Enlarge the terminal to 46 × 14.  q Quit", ACCENT)
            ui.window.refresh()
            return

        side = 16 if width >= 84 else 0
        inspector = (
            32
            if width >= 118
            and self.view.name in GAME_VIEWS
            and self.view.tab not in ("awards", "brackets")
            else 0
        )
        # added this so short windows spend fewer rows on borders and more on the report.
        compact = height < 26
        body_top = 1 if compact else 4
        body_height = height - body_top - (2 if compact else 4)
        body_left = side + 2 if side else 1
        body_width = width - body_left - inspector - 2
        header = 0 if compact else 1
        if not compact:
            ui.frame(0, 1, 3, width - 3, "LeNbaCli")
        ui.put(header, 4, " NBA COURTSIDE ", ACTIVE, True)
        ui.put(
            header, max(21 if compact else 26, width - 29),
            data.now().strftime("%a %b %d  ·  %I:%M %p ET"), DIM
        )

        if side:
            self.draw_menu(body_top, body_height, side)
        if self.view.name == "season":
            title = f"History · {HISTORY_TAB_LABELS.get(self.view.tab, 'Season')}"
        else:
            title = LABELS[self.view.name]
        ui.frame(body_top, body_left, body_height, body_width, title)
        if inspector:
            self.draw_inspector(
                body_top, body_left + body_width + 1, body_height, inspector
            )

        x, y, content = body_left + 3, body_top + 2, body_width - 6
        room = body_height - 3
        if self.picker:
            self.draw_picker(y, x, content, room)
            self.draw_footer()
            ui.window.refresh()
            return
        if self.view.name in DETAIL_TABS:
            matchup = (self.page.matchup if self.page else None) or self.view.matchup
            if matchup:
                used = self.draw_match_header(y, x, content, room, matchup)
                y, room = y + used, room - used
            self.draw_game_tabs(y, x, content)
            y, room = y + 2, room - 2
        elif not side:
            self.draw_tabs(y, x, content)
            y, room = y + 2, room - 2
        if self.page and self.view.name in PROFILE_VIEWS:
            used = self.draw_profile_header(y, x, content, room)
            y, room = y + used, room - used
        if self.view.name == "team":
            self.draw_team_tabs(y, x, content)
            y, room = y + 1, room - 1
        if self.view.name == "season":
            self.draw_history_year(y, x, content)
            y, room = y + 1, room - 1
            self.draw_history_tabs(y, x, content)
            y, room = y + 1, room - 1
        self.report_rows = max(1, room)
        if self.page is None:
            ui.put(
                y,
                x,
                self.error or "Loading NBA data…",
                LIVE if self.error else DIM,
                width=content,
            )
            if self.error:
                ui.put(
                    y + 2, x, "Press r to retry or switch views.", DIM, width=content
                )
        elif self.view.name in GAME_VIEWS and self.view.tab not in (
            "awards",
            "brackets",
        ):
            self.draw_games(y, x, content, room)
        elif self.view.name == "plays":
            self.draw_plays(y, x, content, room)
        elif self.view.name == "rosters":
            self.draw_reflowed_report(roster_lines, y, x, content, room)
        elif self.view.name == "bracket" or (
            self.view.name == "season" and self.view.tab == "brackets"
        ):
            self.draw_reflowed_report(bracket_lines, y, x, content, room)
        else:
            if self.view.name in self.sorts:
                sort, descending = self.sorts[self.view.name]
                label = self.stat_sorts[self.view.name][sort][0].split()[0]
                direction = "↓" if descending else "↑"
                query = self.filters.get(self.view.name)
                caption = f"Sort {label} {direction}  ·  Year {data.season_label(self.page.year)}"
                if query:
                    caption += f"  ·  Filter {query}"
                ui.put(y, x, caption, DIM, width=content)
                y, room = y + 2, room - 2
                self.report_rows = max(1, room)
            self.draw_report(y, x, content, room)

        self.draw_footer()
        ui.window.refresh()

    def draw_menu(self, y, height, width):
        ui = self.screen
        ui.frame(y, 1, height, width, "Browse")
        for index, (number, (key, label)) in enumerate(VIEWS.items(), 1):
            row = y + index
            if row >= y + height - 1:
                break
            active = self.view.name == key or any(
                view.name == key for view, _, _ in self.history
            )
            ui.put(row, 3, f" {number} {label:<9}", ACTIVE if active else DIM, active)

    def draw_tabs(self, y, x, width):
        ui = self.screen
        # did this so the compact tabs use the same keys as the sidebar and keyboard shortcuts.
        short = {"Teams": "TM", "Players": "PL"}
        labels = " ".join(
            f"{number}{short.get(label, label)}" for number, (_, label) in VIEWS.items()
        )
        if width >= 74:
            labels = "  ".join(
                f"{number} {label}" for number, (_, label) in VIEWS.items()
            )
        ui.put(y, x, labels, ACCENT, True, width=width)

    def draw_clickable_tabs(self, y, x, width, buttons, active, hits, gap=2):
        # added this so game, team, and history tabs clip their click areas the same way.
        end = x + width
        for key, button in buttons:
            if x >= end:
                break
            selected = key == active
            self.screen.put(
                y, x, button, ACTIVE if selected else DIM, selected, width=end - x
            )
            hits[key] = (y, x, min(end, x + len(button)))
            x += len(button) + gap

    def draw_game_tabs(self, y, x, width):
        buttons = [(f"game:{key}", f"[ {DETAIL_TABS[key]} ]") for key in self.game_tabs()]
        if sum(len(text) for _, text in buttons) + 2 * (len(buttons) - 1) > width:
            labels = {
                "rosters": "Rosters", "team_stats": "Teams", "plays": "Plays", "box": "Players"
            }
            buttons = [(f"game:{key}", f"[{labels[key]}]") for key in self.game_tabs()]
        self.draw_clickable_tabs(
            y, x, width, buttons, f"game:{self.view.name}", self.team_hits
        )

    def draw_team_tabs(self, y, x, width):
        buttons = [(tab, f"[ {label} ]") for tab, label in TEAM_TABS.items()]
        self.draw_clickable_tabs(
            y, x, width, buttons, self.view.tab or "stats", self.team_hits
        )

    def draw_history_year(self, y, x, width):
        # did this so the year still opens the picker but only takes one row.
        button = f"[ y {data.season_label(self.displayed_year())} ]"
        left = x + (width - len(button)) // 2
        self.screen.put(y, left, button, ACTIVE, True)
        self.season_hits["year"] = (y, left, left + len(button))

    def draw_history_tabs(self, y, x, width):
        gap, pad = (1, "") if width < 52 else (2, " ")
        buttons = [
            (f"tab:{tab}", f"[{pad}{HISTORY_TAB_LABELS[tab]}{pad}]") for tab in HISTORY_TABS
        ]
        total = sum(len(btn) for _, btn in buttons) + gap * (len(buttons) - 1)
        if total > width:
            gap = 0
            total -= len(buttons) - 1
        pos = x + max(0, (width - total) // 2)
        self.draw_clickable_tabs(
            y, pos, x + width - pos, buttons, f"tab:{self.view.tab}", self.season_hits, gap
        )

    def header_team_mark_size(self, room, width):
        if room >= 24 and width >= 66:
            return 16
        if room >= 18 and width >= 55:
            return 13
        if room >= 10 and width >= 40:
            return 9
        return TEAM_INITIAL_WIDTH

    def draw_match_header(self, y, x, width, room, game):
        ui = self.screen
        away = ui.team_code(game.away_code, game.away_id)
        home = ui.team_code(game.home_code, game.home_id)
        size = self.header_team_mark_size(room, width)
        margin = size + 1 if away or home else 0
        text_width = width - 2 * margin
        height = max(3, round(size * 13 / 24)) if margin else 2
        text_y = y + (height - 2) // 2
        offset = max(0, (size - TEAM_INITIAL_WIDTH) // 2)
        ui.draw_team_initials(y, x + offset, away)
        ui.draw_team_initials(y, x + width - margin + offset, home)
        title = f"{game.away_code} @ {game.home_code}"
        if len(game.away) + len(game.home) + 3 <= text_width:
            title = f"{game.away} @ {game.home}"
        score = (
            f"{game.score} · {game.status}"
            if game.score != data.MISSING
            else f"{game.day} · {game.status}"
        )
        ui.put(
            text_y,
            x + margin,
            title[:text_width].center(text_width),
            ACCENT,
            True,
            width=text_width,
        )
        ui.put(
            text_y + 1,
            x + margin,
            score[:text_width].center(text_width),
            LIVE if game.state == "in" else DIM,
            width=text_width,
        )
        return height

    def draw_profile_header(self, y, x, width, room):
        ui, page = self.screen, self.page
        size = self.header_team_mark_size(room, width)
        teams = page.profile_teams
        team_codes = [
            ui.team_code(team.get("abbreviation"), team.get("id")) for team in teams
        ]
        team_codes = [code for code in team_codes if code]
        # Keep room for the team names when a traded player has several teams.
        team_codes = team_codes[: max(1, (width - 20) // (size + 1))]
        offset = max(0, (size - TEAM_INITIAL_WIDTH) // 2)
        for index, code in enumerate(team_codes):
            ui.draw_team_initials(y, x + index * (size + 1) + offset, code)
        margin = len(team_codes) * (size + 1)
        if self.view.name == "player":
            names = " / ".join(
                team.get("displayName") or team.get("abbreviation") or ""
                for team in teams
            )
            subtitle = (
                f"{page.profile_team_label} · {names}" if names else "Team not listed"
            )
            if len(subtitle) > width - margin and names:
                codes = " / ".join(
                    team.get("abbreviation") or team.get("displayName") or ""
                    for team in teams
                )
                subtitle = names if len(names) <= width - margin else codes
        else:
            subtitle = f"{data.season_label(page.year)} regular season"
        height = max(3, round(size * 13 / 24)) if team_codes else 2
        text_y = y + (height - 2) // 2
        name_room = width - margin
        if self.view.name == "player":
            button = "[ y Year ]"
            left = x + width - len(button)
            ui.put(text_y, left, button, ACCENT, True)
            self.team_hits["year"] = (text_y, left, x + width)
            name_room -= len(button) + 1
        ui.put(text_y, x + margin, page.profile_name, ACCENT, True, width=name_room)
        ui.put(text_y + 1, x + margin, subtitle, DIM, width=width - margin)
        return height

    def draw_picker(self, y, x, width, room):
        ui, menu = self.screen, self.picker
        sorting = menu.kind == "sort"
        if sorting:
            order = "Descending ↓" if menu.descending else "Ascending ↑"
            title = f"Sort by column  ·  {order}"
        else:
            title = f"Select season  ·  Ending year {menu.year_text or '____'}"
        ui.put(y, x, title, ACCENT, True, width=width)
        visible = max(1, room - 2)
        start = min(
            max(0, menu.index - visible // 2), max(0, len(menu.options) - visible)
        )
        for index in range(start, min(start + visible, len(menu.options))):
            option = menu.options[index]
            if sorting:
                label = self.stat_sorts[self.view.name][option][0]
            else:
                label = (
                    data.season_label(option)
                    if option is not None
                    else "Career · All seasons"
                )
            selected = menu.index == index
            ui.put(
                y + 2 + index - start,
                x,
                f"{'▸' if selected else ' '} {label}",
                ACTIVE if selected else TEXT,
                selected,
                width=width,
            )

    def draw_games(self, y, x, width, room):
        ui, page = self.screen, self.page
        games = self.games
        query = self.filters.get(self.view.name)
        preseason = self.view.tab == "preseason"
        timeline = self.view.name == "games" and self.view.tab not in (
            "playoffs",
            "preseason",
        )
        compact = width < 78
        preseason_button = (
            ("[ S✓ ]" if compact else "[ Preseason ✓ ]")
            if preseason
            else ("[ S ]" if compact else "[ Preseason ]")
        )
        header_room = width
        if timeline:
            buttons = (
                ("preseason", preseason_button),
                ("playoffs", "[ P ]" if compact else "[ Playoffs ]"),
                ("bracket", "[ B ]" if compact else "[ Bracket ]"),
            )
            header_room = self.draw_season_buttons(y, x, width, buttons)
            button = (
                ("[ L✓ ]" if self.live_only else "[ L ]")
                if compact
                else ("[ Live only ✓ ]" if self.live_only else "[ Live only ]")
            )
            button_x = x + header_room - len(button)
            ui.put(y, button_x, button, LIVE if self.live_only else ACCENT, True)
            self.live_hit = (y, button_x, x + header_room)
            header_room -= len(button) + 1
            day = self.focus_day.isoformat()
            if self.live_only:
                title = f"{len(games)} in progress"
            else:
                today = "Today · " if self.focus_day == data.now().date() else ""
                count = sum(game.day == day for game in games)
                title = f"{today}{day} · {count} games"
                if self.finals_only:
                    title += " · Final only"
        else:
            if self.view.name == "games":
                phase = "preseason" if preseason else "playoffs"
                title = f"{data.season_label(page.year)} {phase} · {len(games)} games"
                playoffs = (
                    ("[ P ]" if compact else "[ Playoffs ]")
                    if preseason
                    else ("[ P✓ ]" if compact else "[ Playoffs ✓ ]")
                )
                buttons = (
                    ("preseason", preseason_button),
                    ("playoffs", playoffs),
                    ("bracket", "[ B ]" if compact else "[ Bracket ]"),
                )
            else:
                phase = " playoffs" if self.view.tab == "playoffs" else ""
                title = f"{data.season_label(page.year)}{phase} · {len(games)} games"
                buttons = ()
            header_room = self.draw_season_buttons(y, x, width, buttons)
        if self.reverse_games:
            title += " · Latest first"
        if query:
            title += f"  ·  Filter {query}"
        ui.put(y, x, title, ACCENT, True, width=header_room)
        if not games:
            if query:
                message = "No games match the filter."
            else:
                message = (
                    "No games are live right now."
                    if timeline and self.live_only
                    else "No games in this date range."
                )
                if preseason:
                    message = "No preseason games are listed for this season."
                elif self.view.tab == "playoffs" or (
                    self.view.name == "season" and self.playoffs_only
                ):
                    message = "No playoff games are listed for this season."
            if room > 2:
                ui.put(y + 2, x, message, DIM, width=width)
            return

        show_rounds = self.is_playoffs_view() and any(
            game.playoff_round for game in games
        )
        champ_art = cowsay_champion(finals_winner(games), width) if show_rounds else ()
        # added two rows per day box so the highlighted game stays visible while scrolling.
        capacity = room - 1

        def round_stage(index):
            return games[index].playoff_round or 5

        def is_round_start(index):
            return index == 0 or round_stage(index - 1) != round_stage(index)

        def is_round_end(index):
            return index == len(games) - 1 or round_stage(index + 1) != round_stage(
                index
            )

        def banner_height(stage, available=capacity):
            if not show_rounds:
                return 0
            if stage == 4:
                return 3 if available >= 6 else 1
            return 1

        first = self.selected
        selected_stage = round_stage(first)
        used = 3
        if show_rounds and is_round_start(first):
            used += banner_height(selected_stage, capacity)
        if show_rounds and is_round_end(first):
            end_h = banner_height(selected_stage, capacity)
            if used + end_h <= capacity:
                used += end_h
            if selected_stage == 4 and champ_art and used + len(champ_art) <= capacity:
                used += len(champ_art)
        while first > self.offset and first > 0:
            prev = first - 1
            same_round = not show_rounds or round_stage(prev) == round_stage(first)
            if games[prev].day == games[first].day and same_round:
                cost = 1
                if show_rounds and is_round_start(prev):
                    cost += banner_height(round_stage(prev), capacity)
            else:
                cost = 3
                if show_rounds and not same_round:
                    cost += banner_height(round_stage(prev), capacity)
                if show_rounds and is_round_start(prev):
                    cost += banner_height(round_stage(prev), capacity)
            if used + cost > capacity:
                break
            first -= 1
            used += cost
        self.offset = first
        row, bottom = y + 1, y + room
        entries = ((index, games[index]) for index in range(self.offset, len(games)))
        group_key = (
            (lambda entry: (entry[1].playoff_round or 5, entry[1].day))
            if show_rounds
            else (lambda entry: (0, entry[1].day))
        )
        for (stage, day), group in groupby(entries, key=group_key):
            items = list(group)
            first_index = items[0][0]
            if show_rounds and is_round_start(first_index):
                banner_h = banner_height(stage, bottom - row)
                if banner_h and bottom - row >= banner_h + 3:
                    self.draw_round_banner(
                        row, x, width, stage, start=True, compact_height=banner_h == 1
                    )
                    row += banner_h
            if bottom - row < 3:
                break
            visible = items[: bottom - row - 2]
            label = f"{day} · {date.fromisoformat(day):%a}"
            if show_rounds:
                round_name = (
                    PLAYOFF_ROUNDS_SHORT[stage]
                    if (width < 66 or stage == 4)
                    else PLAYOFF_ROUNDS[stage]
                )
                label += f" · {round_name}"
            elif any(game.opening_night for _, game in visible):
                label += " · Opening Night"
            if show_rounds and stage == 4:
                ui.playoff_frame(row, x, len(visible) + 2, width, label, finals=True)
            elif show_rounds and stage == 3:
                ui.playoff_frame(row, x, len(visible) + 2, width, label)
            else:
                ui.frame(row, x, len(visible) + 2, width, label)
            for line, (index, game) in enumerate(visible, row + 1):
                self.draw_game_row(
                    line,
                    x + 1,
                    width - 2,
                    game,
                    index == self.selected,
                    playoff_stage=stage if show_rounds else 0,
                )
                self.game_hits[line] = (x, x + width, game)
            row += len(visible) + 2
            last_index = visible[-1][0]
            if show_rounds and len(visible) == len(items) and is_round_end(last_index):
                banner_h = banner_height(stage, bottom - row)
                if banner_h and bottom - row >= banner_h:
                    self.draw_round_banner(
                        row, x, width, stage, start=False, compact_height=banner_h == 1
                    )
                    row += banner_h
                if stage == 4 and champ_art:
                    for text, bold in champ_art:
                        if row >= bottom:
                            break
                        ui.put(row, x, text, SILVER, bold, width=width)
                        row += 1

    def draw_round_banner(self, row, x, width, stage, start=True, compact_height=False):
        ui = self.screen
        title = PLAYOFF_ROUNDS.get(stage, "Playoffs").upper()
        # In latest-first mode, the top of a round is its latest game (END) and bottom is earliest (START).
        is_start = not start if self.reverse_games else start
        if stage == 4:
            if compact_height:
                label = (
                    " ★ ✦ NBA FINALS · START ✦ ★ "
                    if is_start
                    else " ✦ ★ END OF NBA FINALS ★ ✦ "
                )
                inner = max(0, width - len(label))
                left_bar = "═" * (inner // 2)
                right_bar = "═" * (inner - len(left_bar))
                ui.put(row, x, left_bar, SILVER)
                ui.put(
                    row,
                    x + len(left_bar),
                    label,
                    SILVER,
                    True,
                    width=max(0, width - len(left_bar)),
                )
                if right_bar:
                    ui.put(
                        row,
                        x + len(left_bar) + len(label),
                        right_bar,
                        SILVER,
                        width=len(right_bar),
                    )
                return
            ui.put(row, x, ui.finals_rule(width, "╔", "╗"), SILVER)
            inner = max(0, width - 2)
            if is_start:
                if width >= 53:
                    text = "★ ✦ ◆  N B A   F I N A L S  ·  S T A R T  ◆ ✦ ★"
                elif width >= 38:
                    text = "★ ✦ ◆  NBA FINALS · START  ◆ ✦ ★"
                else:
                    text = "★ NBA FINALS · START ★"
            else:
                if width >= 53:
                    text = "✦ ◆ ★  E N D   O F   N B A   F I N A L S  ★ ◆ ✦"
                elif width >= 38:
                    text = "✦ ◆ ★  END OF NBA FINALS  ★ ◆ ✦"
                else:
                    text = "★ END OF NBA FINALS ★"
            ui.put(row + 1, x, "║", SILVER)
            ui.put(
                row + 1, x + 1, text[:inner].center(inner), SILVER, True, width=inner
            )
            ui.put(row + 1, x + width - 1, "║", SILVER)
            ui.put(row + 2, x, ui.finals_rule(width, "╚", "╝"), SILVER)
            return
        if stage == 3:
            if is_start:
                tag = f" ◇ {title} · START ◇ "
                lead = "──◇──"
                tail_end = "──◇──"
            else:
                tag = f" ◇ END OF {title} ◇ "
                lead = "──◇──"
                tail_end = "──◇──"
            fill = max(0, width - len(lead) - len(tag) - len(tail_end))
            ui.put(row, x, lead, PURPLE)
            ui.put(
                row, x + len(lead), tag, PURPLE, False, width=max(0, width - len(lead))
            )
            pos = x + len(lead) + len(tag)
            if fill:
                ui.put(row, pos, "─" * fill, PURPLE, width=fill)
                pos += fill
            if pos < x + width:
                ui.put(row, pos, tail_end, PURPLE, width=max(0, x + width - pos))
            return
        if is_start:
            tag = f" ◆ {title} · START "
            lead = "━━━"
            tail = "━" * max(0, width - len(lead) - len(tag))
            ui.put(row, x, lead, BORDER)
            ui.put(
                row, x + len(lead), tag, ACCENT, True, width=max(0, width - len(lead))
            )
            if tail:
                ui.put(row, x + len(lead) + len(tag), tail, BORDER, width=len(tail))
        else:
            tag = f" ◇ END OF {title} "
            lead = "───"
            tail = "─" * max(0, width - len(lead) - len(tag))
            ui.put(row, x, lead, BORDER)
            ui.put(row, x + len(lead), tag, DIM, width=max(0, width - len(lead)))
            if tail:
                ui.put(row, x + len(lead) + len(tag), tail, BORDER, width=len(tail))

    def draw_season_buttons(self, y, x, width, buttons):
        for key, label in reversed(buttons):
            right = x + width
            left = right - len(label)
            self.screen.put(y, left, label, ACCENT, True)
            self.season_hits[key] = (y, left, right)
            width -= len(label) + 1
        return width

    def draw_game_row(self, row, x, width, game, active, playoff_stage=0):
        full_names = width >= 66
        away, home = (
            (game.away, game.home) if full_names else (game.away_code, game.home_code)
        )
        if game.away_code in game.first_teams:
            away = "◆" + away
        if game.home_code in game.first_teams:
            home = "◆" + home
        matchup = f"{away} @ {home}"
        status_width = 20 if full_names else 11
        name_width = width - status_width - 12
        finals = playoff_stage == 4
        conf_finals = playoff_stage == 3
        star = game.opening_night or finals
        mark = "★" if star else ("◇" if conf_finals else " ")
        prefix = ("▸" if active else " ") + mark
        if finals:
            tone = ACTIVE if active else SILVER
            bold = True
        elif conf_finals:
            tone = ACTIVE if active else PURPLE
            bold = active
        else:
            tone = (
                LIVE
                if game.opening_night
                else (ACTIVE if active or game.first_teams else TEXT)
            )
            bold = active or game.opening_night or bool(game.first_teams)
        self.screen.put(
            row, x, f"{prefix}{matchup[:name_width]:<{name_width}}", tone, bold
        )
        end = x + 2 + name_width
        status_tone = (
            LIVE
            if game.state == "in"
            else (SILVER if finals else (PURPLE if conf_finals else DIM))
        )
        self.screen.put(row, end, " " + game.status[:status_width], status_tone)
        score_tone = (
            ACTIVE
            if active
            else (SILVER if finals else (PURPLE if conf_finals else TEXT))
        )
        self.screen.put(
            row,
            end + status_width + 1,
            f"{game.score:>8}",
            score_tone,
            active or finals,
        )

    def draw_inspector(self, y, x, height, width):
        ui = self.screen
        game = self.selected_game()
        if game and game.playoff_round == 4:
            ui.playoff_frame(y, x, height, width, "★ NBA Finals ★", finals=True)
        elif game and game.playoff_round == 3:
            ui.playoff_frame(y, x, height, width, "◇ Conference Finals ◇")
        else:
            ui.frame(y, x, height, width, "Game details")
        if not game:
            return
        left, content = x + 2, width - 4
        if game.first_teams and height > 14:
            first = ", ".join(game.first_teams)
            ui.put(y + 14, left, f"◆ First game · {first}", ACCENT, width=content)
        elif game.playoff_round and height > 14:
            label = PLAYOFF_ROUNDS.get(game.playoff_round, "")
            if game.playoff_side and game.playoff_round < 4:
                label = f"{game.playoff_side} · {label}"
            prefix = (
                "★ "
                if game.playoff_round == 4
                else ("◇ " if game.playoff_round == 3 else "◆ ")
            )
            tone = (
                SILVER
                if game.playoff_round == 4
                else (PURPLE if game.playoff_round == 3 else ACCENT)
            )
            ui.put(
                y + 14,
                left,
                f"{prefix}{label}",
                tone,
                game.playoff_round == 4,
                width=content,
            )
        away_code = ui.team_code(game.away_code, game.away_id)
        home_code = ui.team_code(game.home_code, game.home_id)
        if game.state == "pre" and height >= 15 and (away_code or home_code):
            ui.put(
                y + 2,
                left,
                f"{game.day}  ·  {game.status}",
                ACCENT,
                True,
                width=content,
            )
            for offset, code in ((0, away_code), (15, home_code)):
                ui.draw_team_initials(
                    y + 4, left + offset + (13 - TEAM_INITIAL_WIDTH) // 2, code
                )
                ui.put(y + 11, left + offset, f"{code:^13}", TEXT, True, width=13)
            ui.put(y + 13, left, game.venue, DIM, width=content)
            return
        side_margin = TEAM_INITIAL_WIDTH + 2
        show_side_initials = bool(
            height >= 15
            and content >= 2 * side_margin + 12
            and (away_code or home_code)
        )
        detail_x = left + side_margin if show_side_initials else left + 2
        detail_width = content - 2 * side_margin if show_side_initials else content - 4
        if show_side_initials:
            ui.draw_team_initials(y + 4, left + 1, away_code)
            ui.draw_team_initials(
                y + 4, left + content - TEAM_INITIAL_WIDTH - 1, home_code
            )
        ui.put(
            y + 3,
            detail_x,
            game.status,
            LIVE if game.state == "in" else ACCENT,
            True,
            width=detail_width,
        )
        if height > 8:
            ui.put(
                y + 5,
                detail_x,
                f"{game.away_code}  {game.score}  {game.home_code}",
                TEXT,
                True,
                width=detail_width,
            )
            ui.put(y + 7, left + 2, game.day, TEXT, width=content - 4)
        if height > 13:
            ui.put(y + 10, left, game.venue, DIM, width=content)
            action = (
                "Enter Rosters"
                if game.state == "pre"
                else "Enter Box score  ·  v Plays"
            )
            ui.put(y + 12, left, action, ACCENT, width=content)

    def draw_plays(self, y, x, width, room):
        ui, page = self.screen, self.page
        game = page.matchup
        title = f"{game.away_code} {game.score} {game.home_code}  ·  {game.status}"
        ui.put(y, x, title, LIVE if game.state == "in" else ACCENT, True, width=width)
        if not page.plays:
            ui.put(y + 1, x, "No play-by-play is available yet.", DIM, width=width)
            return

        row, bottom = y + (2 if room >= 5 else 1), y + room
        for play in page.plays[self.offset :]:
            if row + 1 >= bottom:
                break
            details = f"{play.period}  {play.clock:>5}  {play.team:<3}  {play.score}"
            if play.shot:
                details += f"  ·  {play.shot}"
            ui.put(
                row,
                x,
                details,
                ACCENT if play.scored else DIM,
                play.scored,
                width=width,
            )
            for line in wrap(play.description, width=width - 2):
                row += 1
                if row >= bottom:
                    break
                ui.put(row, x + 2, line, TEXT, play.scored, width=width - 2)
            row += 1

    def draw_report(self, y, x, width, room):
        ui = self.screen
        selected_line = self.targets[self.selected][0] if self.targets else None
        targets_by_line = {
            target[0]: index for index, target in enumerate(self.targets)
        }
        if selected_line is not None:
            # added this so the highlight stays visible even when a conference heading takes up space.
            self.offset = max(min(self.offset, selected_line), selected_line - room + 1)
        for index, line in enumerate(self.lines[self.offset : self.offset + room]):
            target = targets_by_line.get(self.offset + index)
            if target is not None:
                self.target_hits[y + index] = (x, x + width, target)
            tone = ACCENT if self.offset + index == 0 else TEXT
            if line.startswith("──"):
                tone = BORDER
            text = line[self.column :]
            if selected_line is not None:
                active = self.offset + index == selected_line
                text = ("▸ " if active else "  ") + (
                    text[: width - 2].ljust(width - 2) if active else text
                )
                tone = ACTIVE if active else tone
            ui.put(y + index, x, text, tone, tone in (ACCENT, ACTIVE), width=width)

    def draw_footer(self):
        ui = self.screen
        width = ui.width
        row = ui.height - 4
        if ui.height < 26:
            row += 1
        else:
            ui.frame(row, 1, 4, width - 3, "Controls")
        if self.picker:
            if self.picker.kind == "sort":
                keys = "↑↓ Column  ← Asc  → Desc  Enter Apply"
            else:
                keys = self.prompt_error or "↑↓ Season  or type YYYY  ·  Enter Select"
            ui.put(row + 1, 4, keys, ACCENT, width=width - 8)
            ui.put(row + 2, 4, "Esc Cancel", DIM, width=width - 8)
            return
        if self.prompt:
            if self.prompt == "filter":
                label = {
                    "teams": "Team or conference",
                    "players": "Player or team",
                }.get(self.view.name, "Team")
                keys = "Enter Apply  ·  Ctrl+U Clear  ·  Esc Cancel"
            elif self.prompt == "date":
                label = "Date (YYYY-MM-DD)"
                keys = self.prompt_error or "Enter Go  ·  Esc Cancel"
            else:
                label = (
                    "Player name or ID"
                    if self.prompt == "player"
                    else "Team name or abbreviation"
                )
                keys = "Enter Search  ·  Esc Cancel"
            ui.put(row + 1, 4, f"{label} › {self.query}▌", ACCENT, width=width - 8)
            ui.put(row + 2, 4, keys, DIM, width=width - 8)
            return
        if self.view.name == "box":
            controls = "Tab Switch  ↑↓ Select  Enter Player  c Back  q Quit"
        elif self.view.name in DETAIL_TABS:
            controls = "Tab Switch  ↑↓ Scroll  c Back  q Quit"
        elif self.view.name == "team":
            controls = "Tab Stats/Roster  y Year  c Back"
            if width >= 65 and self.view.tab == "roster":
                controls += "  Enter Player"
        elif self.view.name in PROFILE_VIEWS:
            controls = "y Season  ↑↓ Scroll  c Back  q Quit"
        elif self.view.name in self.sorts:
            controls = "↵ Profile  s Sort  f Filter  y Season"
            if width >= 60:
                controls = (
                    "Enter Profile  ↑↓ Select  s Sort  f Filter  y Season  q Quit"
                )
        elif self.view.name == "games":
            latest = "ON" if self.reverse_games else "OFF"
            controls = "[ ] Day  l Live  s Preseason  p PO"
            if self.view.tab in ("playoffs", "preseason"):
                back_key = "p" if self.view.tab == "playoffs" else "s"
                controls = (
                    f"{back_key} All games  b Bracket  o Latest: {latest}  ↵ Open"
                )
            elif width >= 98:
                controls += f"  b Bracket  d Date  o Latest: {latest}  a Today  x Final"
            elif width >= 86:
                controls += "  b Bracket  d Date  a Today  x Final"
        elif self.view.name == "season":
            if self.view.tab == "awards":
                controls = "Tab Switch tab  y Year  Enter Player  q Quit"
            elif self.view.tab == "brackets":
                controls = "Tab Switch tab  y Year  ↑↓ Scroll  q Quit"
            else:
                latest = "ON" if self.reverse_games else "OFF"
                if width >= 72:
                    controls = f"Tab Switch tab  y Year  o Latest first: {latest}  f Filter  q Quit"
                else:
                    controls = f"Tab Switch  y Year  o Latest: {latest}"
        elif self.view.name == "bracket":
            controls = "↑↓ Scroll  c Back  q Quit"
        elif self.view.name in SEASON_VIEWS:
            controls = "v Plays  f Filter  y Season  q Quit"
            if width >= 60:
                controls = "Enter Open  v Plays  f Filter  y Season  q Quit"
        else:
            controls = "↵ Open  v Plays  f Filter  q Quit"
        ui.put(row + 1, 4, controls, TEXT, width=width - 8)

        caption = "NBA data"
        tone = DIM
        if self.error:
            caption = f"Feed unavailable · {self.error}"
            tone = LIVE
        elif self.loading:
            caption = (
                "Loading NBA data…"
                if self.last_update is None
                else "Refreshing NBA data…"
            )
        elif self.last_update:
            caption = "Updated " + self.last_update.strftime("%H:%M:%S ET")
            if self.page and self.page.source and width >= 80:
                caption += f" · {self.page.source}"
            if self.realtime():
                remaining = max(0, int(self.next_update - time.monotonic() + 0.999))
                caption += f"  ·  Next refresh in {remaining}s"
                if width >= 84:
                    span = 16
                    filled = round(
                        span * (1 - min(1, remaining / self.refresh_interval()))
                    )
                    ui.put(row + 2, width - span - 5, "━" * filled, ACCENT)
                    ui.put(
                        row + 2,
                        width - span - 5 + filled,
                        "─" * (span - filled),
                        BORDER,
                    )
        ui.put(row + 2, 4, caption, tone, width=width - 8)


def run(season_games, game_row, reports, stat_sources, stat_sorts, refresh):
    feed = Feed(season_games, game_row, reports, stat_sources)

    def interact(window):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        curses.mousemask(CLICK | SCROLL_UP | SCROLL_DOWN)
        window.timeout(250)
        app = Dashboard(Screen(window), feed, refresh, stat_sorts)
        app.request()
        redraw, size, next_draw = True, None, 0
        while True:
            changed = app.poll()
            measured = window.getmaxyx()
            now = time.monotonic()
            # added this so idle polling doesn't repaint the screen four times a second.
            if redraw or changed or measured != size or now >= next_draw:
                app.render(measured)
                size, next_draw = measured, now + 1
            redraw = False
            try:
                key = window.get_wch()
            except curses.error:
                continue
            if not app.handle(key):
                return
            redraw = True

    curses.wrapper(interact)
