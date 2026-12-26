# LeNbaCli

NBA scores, schedules, and stats from the terminal. Live data requires an internet connection. No API key is required.

## Run it

Run the standalone macOS executable from Terminal with `./dist/LeNbaCli`. It includes Python, the data clients, and the historical records. The build targets the architecture of the Python used to create it.

With Python 3.13 and `make` installed, run this command from the project folder to build or update `dist/LeNbaCli`.

```sh
make build
```

To run from source, use Python 3.10 or newer and system timezone data. From this directory, run the following commands.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./LeNbaCli.py
```

The default command opens a full-screen dashboard on today's NBA games. The Games timeline and active box scores refresh every 30 seconds while viewing the current slate. Active play-by-play refreshes every 10 seconds. Use `./dist/LeNbaCli tui --refresh 15` to change the dashboard interval. Play-by-play uses the shorter of that interval and 10 seconds.

The dashboard inherits your terminal's background and its transparency setting. The theme adds color to text, borders, and team initials.

The Games timeline groups matchups by their Eastern Time date. Scroll up for past games and scores, or down for upcoming games. Use `[` / `]` to move one calendar day, `d` to enter a date, or `a` to jump to today. Press `l` or click **Live only** to toggle games in progress. Use `p` or **Playoffs** for the current season's playoff games, and `b` or **Bracket** for its bracket.

**History** (`4`) opens at the first game of the most recent completed season. Press `y` to pick an earlier year, `p` or **Playoffs** to toggle playoff games, and `b` or **Bracket** to open that year's playoff series and scores. Press Tab, `a`, or **Awards** to switch between games and award winners for the same year. Enter on a winner opens their stats and honors for that season.

Preseason is hidden in both game lists. Press `s` or **Preseason** to see it on its own. **★** marks games on the first regular-season date, and **◆** marks the team playing its first regular-season game, even when it opens on a later date.

Click a game row in a mouse-enabled terminal, or highlight it and press Enter. Upcoming games open the **Rosters** tab with both teams' listed players, jersey numbers, and positions when available. Rosters can change before tip-off. Press Tab to switch game tabs. The play log shows the newest action first, including the game clock, running score, shot type, and reported assists.

In **Teams** (`2`), click a team or press Enter to open **Stats**. Press Tab or click **Roster** to see that season's players. Click a player or press Enter to open their stats in the same season.

On a player profile, press `y` or click **Year** to switch seasons. **This season's honors** lists awards for that year or tells you when none are recorded. **Career achievements** stays visible on the profile, and **Career · All seasons** opens the complete stat history. Press `c` or Esc to trace your way back through the roster and team list.

| Key                          | Action                                                                                                                   |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `1`–`4`                      | Open Games, Teams, Players, or History in that order                                                                     |
| ↑ / ↓ or Page Up / Page Down | Browse games or scroll a report                                                                                          |
| ← / →                        | Move a day in Games or scroll wide stat tables horizontally                                                              |
| Enter / `c` / Esc            | Open the highlighted game, team, or player, or return to the previous view                                               |
| Tab / `v`                    | Switch between History, game, or team profile tabs, or jump from a game list to Play-by-play                             |
| `l`                          | Toggle Live only in Games                                                                                                |
| `x`                          | Toggle finished games only in Games                                                                                      |
| `p` / `b`                    | Toggle playoff games or open the bracket in Games or History                                                             |
| `s`                          | Toggle Preseason in Games or History. In Teams or Players, pick a sort column                                            |
| `f`                          | Filter game lists by team, Teams by team or conference, and Players by player or team. Submit a blank filter to clear it |
| `y`                          | Pick a season or type its four-digit ending year. Changes made inside a profile apply to that profile                    |
| `d` / `a`                    | Pick a date or jump to today in Games. In History, `a` switches to or from Awards                                        |
| `[` / `]`                    | Move a day in Games, or change the season in season and stat views                                                       |
| `p` / `t`                    | Search for a player or team. In Games and History, `p` toggles playoffs                                                  |
| `r`                          | Refresh the current view                                                                                                 |
| `q`                          | Quit                                                                                                                     |

Match and profile headers show each team's bold, two-letter initials in its brand colors in a 256-color terminal. Player profiles show the teams from the selected season or the current or latest recorded team on the career view. Team names and abbreviations remain available in monochrome.

## One-shot commands

Use the commands below for plain output. A bare invocation also prints today's games when piped. The `box` command takes a game ID from the last column of a scoreboard.

| Command                                                | What it shows                                                                    |
| ------------------------------------------------------ | -------------------------------------------------------------------------------- |
| `./dist/LeNbaCli today --date 2026-01-15`                   | Scores and start times for a specific day                                        |
| `./dist/LeNbaCli live --watch`                              | Live scores and game clocks, refreshed every 30 seconds                          |
| `./dist/LeNbaCli season --season 2025-26`                   | The selected season's games with preseason hidden                                |
| `./dist/LeNbaCli season --season 2025-26 --phase preseason` | Only preseason games                                                             |
| `./dist/LeNbaCli schedule --team BOS --limit 10`            | The next ten scheduled Celtics games                                             |
| `./dist/LeNbaCli schedule --date 2026-01-15`                | The entire January 15 slate, including final scores                              |
| `./dist/LeNbaCli results --season 2025-26 --phase playoffs` | Completed playoff games, newest first                                            |
| `./dist/LeNbaCli teams --conference west`                   | Western Conference standings, records, points for and against, and streaks       |
| `./dist/LeNbaCli team LAL --season 2025-26`                 | Lakers scoring, rebounding, shooting, and other team averages                    |
| `./dist/LeNbaCli player "Michael Jordan"`                   | Season-by-season averages, career averages, championships, and individual honors |
| `./dist/LeNbaCli leaders --stat reb --min-games 40`         | Players ranked by rebounds per game with at least 40 games played                |
| `./dist/LeNbaCli box 401810433`                             | Individual player stats for one game                                             |Í
| `./dist/LeNbaCli plays 401810844 --limit 10`                | The ten most recent plays for one game                                           |

A season can be entered as `2025-26` or its ending year, `2026`. Add `--team` to a scoreboard or season command to follow one franchise. Player searches also accept an ESPN player ID, and `player --season` narrows the stats table while showing career honors. Individual honors include DPOY, MVP, Finals MVP, Rookie of the Year, and All-NBA selections when available.

## Data coverage

- **NBA.com** is the preferred source for today's scoreboard, supported season schedules, box scores, play-by-play, and rosters. [nba_api](https://github.com/swar/nba_api)
- **Basketball Reference** supplies standings, player career records and award history, franchise Finals records, and completed playoff brackets. The bundled awards and Finals snapshots run through 2025–26. [Basketball Reference Web Scraper](https://github.com/jaebradley/basketball_reference_web_scraper) · [Playoff history](https://www.basketball-reference.com/playoffs/) · [Award history](https://www.basketball-reference.com/awards/)
- **ESPN** supplies backup game feeds, player and team lookups, league leaderboards, and some stats and honors. Historical player championship years from Basketball Reference are used when its playoff history agrees with its title count. The existing championship index fills gaps. [ESPN NBA](https://www.espn.com/nba/) · [Backup championship index](https://sportsringcount.com/most-rings-in-nba-history/)
