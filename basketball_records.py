"""Basketball Reference records, adapted to the existing stats and profile screens."""

import json
import re
import time
import unicodedata
from functools import lru_cache
from pathlib import Path
from threading import Lock
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import nba_sources

BASE = "https://www.basketball-reference.com"
CURRENT_CODES = {
    "GSW": "GS",
    "NYK": "NY",
    "NOP": "NO",
    "SAS": "SA",
    "UTA": "UTAH",
    "WAS": "WSH",
    "BRK": "BKN",
    "CHO": "CHA",
    "PHO": "PHX",
}
FRANCHISE_CODES = {
    "PHW": "GS",
    "SFW": "GS",
    "MNL": "LAL",
    "NJN": "BKN",
    "NYN": "BKN",
    "SEA": "OKC",
    "FTW": "DET",
    "STL": "ATL",
    "MLH": "ATL",
    "TRI": "ATL",
    "SYR": "PHI",
    "ROC": "SAC",
    "CIN": "SAC",
    "KCO": "SAC",
    "WSB": "WSH",
    "CAP": "WSH",
    "BAL": "WSH",
    "CHP": "WSH",
    "SDC": "LAC",
    "BUF": "LAC",
    "VAN": "MEM",
    "NOJ": "UTAH",
    "NOK": "NO",
    "NOH": "NO",
    "CHH": "CHA",
    "CHA": "CHA",
    "CHB": "CHA",
    "SDR": "HOU",
    "SAA": "SA",
}
AWARD_FILES = {
    "MVP": "mvp",
    "Defensive Player of the Year": "dpoy",
    "Rookie of the Year": "roy",
    "Sixth Man of the Year": "smoy",
    "Most Improved Player": "mip",
}
PROFILE_FIELDS = (
    ("GP", "games", "g"),
    ("MIN", "mp_per_g", "mp_per_g"),
    ("PTS", "pts_per_g", "pts_per_g"),
    ("REB", "trb_per_g", "trb_per_g"),
    ("AST", "ast_per_g", "ast_per_g"),
    ("STL", "stl_per_g", "stl_per_g"),
    ("BLK", "blk_per_g", "blk_per_g"),
    ("FG%", "fg_pct", "fg_pct"),
    ("3P%", "fg3_pct", "fg3_pct"),
    ("FT%", "ft_pct", "ft_pct"),
)


class Unavailable(Exception):
    """Basketball Reference could not supply the requested record."""


_page_cache = {}
_page_lock = Lock()
_session = None
_session_lock = Lock()
PAGE_TTL = 300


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
            adapter = HTTPAdapter(pool_connections=8, pool_maxsize=8)
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            session.headers.update({"User-Agent": "LeNbaCli/1.0"})
            _session = session
        except ImportError:
            _session = False
    return _session


def read_page(path):
    try:
        from lxml import html
    except ImportError as error:
        raise Unavailable(f"Basketball Reference could not load {path}.") from error

    now = time.monotonic()
    with _page_lock:
        entry = _page_cache.get(path)
        if entry is not None and now - entry[0] < PAGE_TTL:
            body = entry[1]
        else:
            body = None

    if body is None:
        session = _http_session()
        try:
            if session:
                response = session.get(BASE + path, timeout=5)
                response.raise_for_status()
                body = response.content
            else:
                # added a timeout here because the scraper's public requests don't set one.
                request = Request(BASE + path, headers={"User-Agent": "LeNbaCli/1.0"})
                with urlopen(request, timeout=5) as response:
                    body = response.read()
        except Exception as error:
            raise Unavailable(f"Basketball Reference could not load {path}.") from error
        with _page_lock:
            if len(_page_cache) >= 32:
                _page_cache.pop(next(iter(_page_cache)))
            _page_cache[path] = (time.monotonic(), body)

    try:
        return html.fromstring(body)
    except ValueError as error:
        raise Unavailable(f"Basketball Reference could not load {path}.") from error


def franchise_id(code, name):
    if code == "BLB":
        return name
    standard = FRANCHISE_CODES.get(code, CURRENT_CODES.get(code, code))
    return nba_sources.team_id_for_code(standard) or name


def playoff_round(label):
    title = label.casefold()
    side = "East" if "east" in title else "West" if "west" in title else ""
    if "first" in title or "1st" in title:
        return 1, side
    if (
        "semifinal" in title
        or "2nd round" in title
        or "second round" in title
        or "semi-final" in title
        or "semis" in title
    ):
        return 2, side
    if (
        "conference final" in title
        or "division final" in title
        or "conf. final" in title
        or "conf final" in title
    ):
        return 3, side
    if "final" in title:
        return (3, side) if side else (4, side)
    return 0, side


def playoff_series(year):
    root = read_page(f"/playoffs/NBA_{year}.html")
    series = []
    for row in root.xpath('//table[@id="all_playoffs"]/tbody/tr'):
        teams = row.xpath('./td[2]/a[starts-with(@href,"/teams/")]')
        score = re.search(r"\((\d+)[–-](\d+)\)", row.xpath("string(./td[2])"))
        stage, side = playoff_round(row.xpath("string(./th[1]|./td[1])"))
        if len(teams) == 2 and stage and score:
            codes = [
                nba_sources.team_code(link.get("href").split("/")[2]) for link in teams
            ]
            series.append(
                (stage, side, codes[0], int(score[1]), codes[1], int(score[2]))
            )
    return sorted(series)


def team(code, name):
    code = CURRENT_CODES.get(code, code)
    return {"id": franchise_id(code, name), "displayName": name, "abbreviation": code}


def cell(row, *keys):
    for key in keys:
        matches = row.xpath(f'./*[@data-stat="{key}"]')
        if matches:
            return matches[0].text_content().strip()
    return ""


def standings(year):
    try:
        from basketball_reference_web_scraper.html import StandingsPage
        from basketball_reference_web_scraper.parser_service import ParserService
    except ImportError as error:
        raise Unavailable(
            "Install basketball_reference_web_scraper to use Basketball Reference standings."
        ) from error

    root = read_page(f"/leagues/NBA_{year}.html")
    divisions = StandingsPage(root).division_standings
    if (
        not divisions
        or not divisions.eastern_conference_table
        or not divisions.western_conference_table
    ):
        raise Unavailable(
            "Basketball Reference did not list conference standings for this season."
        )
    parser = ParserService()
    children = []
    for label, short, div in (
        ("Eastern", "East", divisions.eastern_conference_table),
        ("Western", "West", divisions.western_conference_table),
    ):
        records = parser.parse_division_standings(div.rows)
        # did this so the scraper supplies the win/loss record and the conference table supplies points and seeding.
        by_name = {
            re.sub(r"[^a-z0-9]", "", row["team"].value.lower()): row
            for row in records
            if row.get("team")
        }
        entries = []
        for row in root.xpath(f'//table[@id="confs_standings_{short[0]}"]/tbody/tr'):
            anchors = row.xpath('./*[@data-stat="team_name"]/a')
            if not anchors:
                continue
            name = anchors[0].text_content()
            code = anchors[0].get("href").split("/")[2]
            record = by_name.get(re.sub(r"[^a-z0-9]", "", name.lower()), {})
            points, against = cell(row, "pts_per_g"), cell(row, "opp_pts_per_g")
            try:
                diff = f"{float(points) - float(against):+.1f}"
            except ValueError:
                diff = "—"
            stats = {
                "wins": record.get("wins", cell(row, "wins")),
                "losses": record.get("losses", cell(row, "losses")),
                "winPercent": cell(row, "win_loss_pct"),
                "gamesBehind": cell(row, "gb"),
                "avgPointsFor": points,
                "avgPointsAgainst": against,
                "differential": diff,
                "playoffSeed": len(entries) + 1,
                "streak": cell(row, "streak"),
            }
            entries.append(
                {
                    "team": team(code, name),
                    "stats": [
                        {
                            "name": field,
                            "displayValue": (
                                str(value) if value != "" and value is not None else "—"
                            ),
                        }
                        for field, value in stats.items()
                    ],
                }
            )
        if not entries:
            raise Unavailable("Basketball Reference returned incomplete standings.")
        children.append(
            {
                "name": f"{label} Conference",
                "abbreviation": short,
                "standings": {"entries": entries},
            }
        )
    return {
        "children": children,
        "season": {"year": year},
        "source": "Basketball Reference",
    }


def roster(name, year):
    try:
        from basketball_reference_web_scraper.data import Team
        from basketball_reference_web_scraper.models.calculators import (
            calculate_team_abbreviation_from_team_and_season,
        )
        from basketball_reference_web_scraper.parser_service import ParserService
        from basketball_reference_web_scraper.team_season.html import TeamSeasonPage
    except ImportError as error:
        raise Unavailable(
            "Install the Basketball Reference scraper to use its rosters."
        ) from error
    try:
        franchise = Team(name.upper().replace("LA CLIPPERS", "LOS ANGELES CLIPPERS"))
        # did this so a past season uses the franchise abbreviation from that year.
        code = calculate_team_abbreviation_from_team_and_season(
            team=franchise, season_end_year=year
        ).value
        root = read_page(f"/teams/{code}/{year}.html")
        return ParserService().parse_roster_data(TeamSeasonPage(html=root))
    except (KeyError, TypeError, ValueError) as error:
        raise Unavailable("Basketball Reference did not return this roster.") from error


@lru_cache(maxsize=1)
def awards_index():
    path = Path(__file__).with_name("bref_awards.json")
    return json.loads(path.read_text(encoding="utf-8"))


def award_winners(year):
    index = awards_index()
    labels = (*AWARD_FILES, "Finals MVP", "All-Star MVP")
    # did this so the winner list uses the archived season rather than the player's career totals.
    return [
        (label, index["labels"][slug], slug)
        for label in labels
        for slug, awards in index["players"].items()
        if year in awards.get(label, ())
    ]


def profile_for_slug(slug, finals):
    if not re.fullmatch(r"[a-z]+\d{2}", slug):
        raise Unavailable("Invalid Basketball Reference player ID.")
    root = read_page(f"/players/{slug[0]}/{slug}.html")
    names = root.xpath('//*[@id="meta"]//h1/span/text()')
    if not names:
        raise Unavailable("Basketball Reference didn't return this player.")
    stats, badges = career_stats(root, {}, finals)
    career = stats["categories"][0]["statistics"]
    debut = min(row["season"]["year"] for row in career) - 1
    return (
        {"displayName": names[0], "debutYear": debut},
        stats,
        awards_for(slug, [], badges),
    )


def player_page(name, name_key):
    index = awards_index()
    slug = index["names"].get(name_key)
    if not slug:
        parts = [name_key_for_part(part) for part in name.split()]
        if len(parts) >= 2 and parts[0] and parts[-1]:
            slug = parts[-1][:5] + parts[0][:2] + "01"
    if slug:
        try:
            root = read_page(f"/players/{slug[0]}/{slug}.html")
            page_name = root.xpath('//*[@id="meta"]//h1/span/text()')
            if page_name and name_key_for_part(page_name[0]) == name_key:
                return slug, root
        except Unavailable:
            pass
    search = read_page("/search/search.fcgi?" + urlencode({"search": name}))
    for node in search.xpath('//div[contains(@class,"search-item-name")]/a'):
        href = node.get("href", "")
        if re.fullmatch(r"/players/[a-z]/[a-z0-9]+\.html", href):
            label = re.split(r"\s+\(\d{4}", node.text_content(), maxsplit=1)[0]
            if name_key_for_part(label) == name_key:
                return href.rsplit("/", 1)[1][:-5], read_page(href)
    raise Unavailable("Basketball Reference didn't return an exact player match.")


def name_key_for_part(name):
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", name.casefold())
        if char.isalnum()
    )


def season_end(row):
    text = cell(row, "year_id", "season")
    match = re.fullmatch(r"(\d{4})[-–]\d{2}", text)
    return int(match[1]) + 1 if match else None


def career_stats(root, existing, finals):
    teams = dict(existing.get("teams") or {})
    post_titles = set()
    expected = None
    badges = [
        " ".join(text.split()) for text in root.xpath('//*[@id="bling"]//li//a/text()')
    ]
    for badge in badges:
        match = re.fullmatch(r"(?:(\d+)x\s+|(?:\d{4}-\d{2})\s+)?NBA Champ", badge)
        if match:
            expected = int(match[1] or 1)
            break

    def parse_table(table_id):
        rows = []
        for row in root.xpath(f'//table[@id="{table_id}"]/tbody/tr'):
            year = season_end(row)
            if (
                not year
                or cell(row, "comp_name_abbr", "lg_id") != "NBA"
                or not cell(row, "games", "g")
            ):
                continue
            code = cell(row, "team_name_abbr", "team_id")
            link = row.xpath(
                './*[@data-stat="team_name_abbr" or @data-stat="team_id"]/a'
            )
            if link:
                name = link[0].get("title") or link[0].text_content()
                info = team(code, name)
                # added this so Basketball Reference abbreviations can reuse the team names already shown in profiles.
                same_team = next(
                    (
                        value
                        for value in teams.values()
                        if str(value.get("id")) == info["id"]
                    ),
                    None,
                )
                teams[code] = (
                    same_team
                    if same_team
                    and same_team.get("abbreviation") == info["abbreviation"]
                    else {
                        **info,
                        "displayName": (
                            name
                            if name != code
                            else (same_team or {}).get("displayName", code)
                        ),
                    }
                )
            rows.append(
                {"season": {"year": year}, "teamSlug": code, "stats": stat_values(row)}
            )
        totals = root.xpath(
            f'//table[@id="{table_id}"]/tfoot/tr[td[@data-stat="games"] or td[@data-stat="g"]]'
        )
        return rows, stat_values(totals[0]) if totals else ()

    regular, regular_totals = parse_table("per_game_stats")
    playoffs, playoff_totals = parse_table("per_game_stats_post")
    for row in root.xpath('//table[@id="per_game_stats_post"]/tbody/tr'):
        year = season_end(row)
        code = cell(row, "team_name_abbr", "team_id")
        if year and code and (year, franchise_id(code, code)) in finals:
            post_titles.add(year)
    if not regular:
        raise Unavailable("Basketball Reference did not return NBA career rows.")
    labels = [label for label, *_ in PROFILE_FIELDS]
    result = {
        **existing,
        "teams": teams,
        "categories": [
            {
                "name": "averages",
                "labels": labels,
                "statistics": regular,
                "totals": regular_totals,
            },
            {
                "name": "playoff_averages",
                "labels": labels,
                "statistics": playoffs,
                "totals": playoff_totals,
            },
        ],
        "record_source": "Basketball Reference",
    }
    # did this so playoff appearances confirm title years without guessing when the honor count differs.
    if expected is not None and len(post_titles) == expected:
        result["championship_years"] = sorted(post_titles, reverse=True)
    return result, badges


def stat_values(row):
    result = []
    for label, *keys in PROFILE_FIELDS:
        value = cell(row, *keys)
        if value and label.endswith("%"):
            try:
                value = f"{float(value) * 100:.1f}"
            except ValueError:
                pass
        result.append(value or "—")
    return result


def awards_for(slug, backups, badges):
    index = awards_index()
    official = index["players"].get(slug, {})
    cutoff = index["through"]
    labels = set(index["categories"])
    awards = []
    for award in backups:
        if award["name"] not in labels:
            awards.append(award)
    for label in index["categories"]:
        years = set(official.get(label, ()))
        # did this so a newer award can still appear before the bundled history is updated.
        years.update(
            int(year)
            for award in backups
            if award["name"] == label
            for year in award.get("seasons", ())
            if str(year).isdigit() and int(year) > cutoff
        )
        if years:
            awards.append(
                {
                    "league": "nba",
                    "name": label,
                    "displayCount": f"{len(years)}x",
                    "seasons": sorted(years, reverse=True),
                }
            )
    stars = next(
        (
            re.fullmatch(r"(?:(\d+)x\s+)?All Star", badge)
            for badge in badges
            if badge.endswith("All Star")
        ),
        None,
    )
    if stars and not any(award["name"] == "NBA All-Star" for award in awards):
        awards.append(
            {
                "league": "nba",
                "name": "NBA All-Star",
                "displayCount": f"{stars[1] or '1'}x",
                "seasons": [],
            }
        )
    return awards
