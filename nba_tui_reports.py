"""Format the dashboard reports that reflow when the terminal resizes."""

from itertools import zip_longest

import nba_data as data


# added this here so report layout can be used without a curses window.
def roster_lines(page, width):
    game = page.matchup
    header = (
        f"{game.away_code} @ {game.home_code} · {game.day} · {game.status}",
        "Team rosters · Players may change before tip-off.",
        "",
    )

    def side_lines(roster):
        name, players, unavailable = roster
        if not players:
            message = (
                "Roster feed unavailable."
                if unavailable
                else "No roster listed for this season."
            )
            return (name, message)
        return (
            name,
            "  #  POS  PLAYER",
            *(
                f"{player.number:>3}  {player.position:<3}  {player.name}"
                for player in players
            ),
        )

    away, home = (side_lines(roster) for roster in page.rosters)
    if width < 72:
        return (*header, *away, "", *home)
    # did this so both teams are visible together when there is enough room.
    column = (width - 4) // 2
    return (
        *header,
        *(
            f"{left[:column]:<{column}}    {right[:column]}"
            for left, right in zip_longest(away, home, fillvalue="")
        ),
    )

def bracket_lines(page, width):
    title = f"NBA · {data.season_label(page.year)} playoff bracket"
    if not page.series:
        return title, "", "The playoff bracket isn't available for this season yet."

    def format_series(row):
        if not row:
            return "TBD"
        _, _, a, wins, b, losses = row
        return f"{a} {wins}–{losses} {b}"

    def order_conference(side):
        r1 = [row for row in page.series if row[0] == 1 and row[1] == side]
        sf = [row for row in page.series if row[0] == 2 and row[1] == side]
        cf = [row for row in page.series if row[0] == 3 and row[1] == side]
        # Order Round 1 matchups so each pair feeds directly into its Semifinal.
        if sf and r1:
            ordered_r1 = []
            used = set()
            for _, _, a, _, b, _ in sf[:2]:
                for team in (a, b):
                    match = next(
                        (
                            idx
                            for idx, row in enumerate(r1)
                            if idx not in used and team in (row[2], row[4])
                        ),
                        None,
                    )
                    if match is not None:
                        ordered_r1.append(r1[match])
                        used.add(match)
            ordered_r1.extend(row for idx, row in enumerate(r1) if idx not in used)
            r1 = ordered_r1
        return r1, sf, cf

    west_r1, west_sf, west_cf = order_conference("West")
    east_r1, east_sf, east_cf = order_conference("East")
    finals = [row for row in page.series if row[0] == 4]
    other = [
        row
        for row in page.series
        if row[0] not in (1, 2, 3, 4)
        or (row[0] in (1, 2, 3) and row[1] not in ("East", "West"))
    ]

    finals_row = finals[0] if finals else None
    finals_champ = ""
    if finals_row and finals_row[3] != finals_row[5]:
        finals_champ = (
            finals_row[2] if finals_row[3] > finals_row[5] else finals_row[4]
        )

    has_conferences = bool(
        west_r1 or west_sf or west_cf or east_r1 or east_sf or east_cf
    )
    if has_conferences and width >= 104:
        # Full NBA 2K-style mirrored East vs West bracket with Finals in the center.
        wide = width >= 124
        box_w = 15 if wide else 13
        fin_w = 18 if wide else 16
        conn = 3 if wide else 2
        fin_conn = 2 if wide else 1
        total_w = 6 * box_w + fin_w + 4 * conn + 2 * fin_conn
        grid_h = 19
        canvas = [[" "] * total_w for _ in range(grid_h)]

        def put_str(y, x, text):
            for i, ch in enumerate(text):
                if 0 <= y < grid_h and 0 <= x + i < total_w:
                    canvas[y][x + i] = ch

        def draw_box(y, x, w, text, style="std"):
            inner = w - 2
            label = text[:inner].center(inner)
            if style == "cf":
                put_str(y, x, "╭◇" + "─" * (inner - 2) + "◇╮")
                put_str(y + 1, x, f"│{label}│")
                put_str(y + 2, x, "╰◇" + "─" * (inner - 2) + "◇╯")
            else:
                put_str(y, x, "╭" + "─" * inner + "╮")
                put_str(y + 1, x, f"│{label}│")
                put_str(y + 2, x, "╰" + "─" * inner + "╯")

        def draw_finals_box(y, x, w):
            inner = w - 2
            put_str(y, x, "╔═✦" + "═" * (inner - 4) + "✦═╗")
            put_str(y + 1, x, "║" + "★ NBA FINALS ★"[:inner].center(inner) + "║")
            put_str(
                y + 2,
                x,
                "║" + format_series(finals_row)[:inner].center(inner) + "║",
            )
            champ_line = (
                f"★ CHAMP: {finals_champ}" if finals_champ else "Championship"
            )
            put_str(y + 3, x, "║" + champ_line[:inner].center(inner) + "║")
            put_str(y + 4, x, "╚═✦" + "═" * (inner - 4) + "✦═╝")

        def draw_join_right(x, top_y, bot_y):
            mid_y = (top_y + bot_y) // 2
            turn = x + (1 if conn >= 3 else 0)
            if conn >= 3:
                put_str(top_y, x, "─┐")
                put_str(bot_y, x, "─┘")
            else:
                put_str(top_y, x, "┐")
                put_str(bot_y, x, "┘")
            for yy in range(top_y + 1, bot_y):
                put_str(yy, turn, "│")
            put_str(mid_y, turn, "├─")

        def draw_join_left(x, top_y, bot_y):
            mid_y = (top_y + bot_y) // 2
            turn = x + 1
            if conn >= 3:
                put_str(top_y, turn, "┌─")
                put_str(bot_y, turn, "└─")
            else:
                put_str(top_y, turn, "┌")
                put_str(bot_y, turn, "└")
            for yy in range(top_y + 1, bot_y):
                put_str(yy, turn, "│")
            put_str(mid_y, x, "─┤")

        x_wr1 = 0
        x_wsf = x_wr1 + box_w + conn
        x_wcf = x_wsf + box_w + conn
        x_fin = x_wcf + box_w + fin_conn
        x_ecf = x_fin + fin_w + fin_conn
        x_esf = x_ecf + box_w + conn
        x_er1 = x_esf + box_w + conn

        # Conference & round headers
        west_span = x_wcf + box_w
        east_start = x_ecf
        east_span = total_w - east_start
        put_str(0, 0, "◆ WESTERN CONFERENCE ◆".center(west_span))
        put_str(0, east_start, "◆ EASTERN CONFERENCE ◆".center(east_span))
        put_str(1, x_wr1, "First Round".center(box_w))
        put_str(1, x_wsf, "Semifinals".center(box_w))
        put_str(1, x_wcf, "West Finals".center(box_w))
        put_str(1, x_fin, "★ FINALS ★".center(fin_w))
        put_str(1, x_ecf, "East Finals".center(box_w))
        put_str(1, x_esf, "Semifinals".center(box_w))
        put_str(1, x_er1, "First Round".center(box_w))

        r1_ys = (3, 7, 11, 15)
        sf_ys = (5, 13)
        cf_y = 9
        fin_y = 8

        # added this so both conferences use the same round layout, including empty slots.
        for x_pos, slots, series, style in (
            (x_wr1, r1_ys, west_r1, "std"),
            (x_er1, r1_ys, east_r1, "std"),
            (x_wsf, sf_ys, west_sf, "std"),
            (x_esf, sf_ys, east_sf, "std"),
            (x_wcf, (cf_y,), west_cf, "cf"),
            (x_ecf, (cf_y,), east_cf, "cf"),
        ):
            for index, row in enumerate(slots):
                matchup = series[index] if index < len(series) else None
                draw_box(row, x_pos, box_w, format_series(matchup), style=style)
        draw_finals_box(fin_y, x_fin, fin_w)

        # Tree connectors
        draw_join_right(x_wr1 + box_w, r1_ys[0] + 1, r1_ys[1] + 1)
        draw_join_right(x_wr1 + box_w, r1_ys[2] + 1, r1_ys[3] + 1)
        draw_join_right(x_wsf + box_w, sf_ys[0] + 1, sf_ys[1] + 1)
        put_str(cf_y + 1, x_wcf + box_w, "─" * fin_conn)

        put_str(cf_y + 1, x_fin + fin_w, "─" * fin_conn)
        draw_join_left(x_ecf + box_w, sf_ys[0] + 1, sf_ys[1] + 1)
        draw_join_left(x_esf + box_w, r1_ys[0] + 1, r1_ys[1] + 1)
        draw_join_left(x_esf + box_w, r1_ys[2] + 1, r1_ys[3] + 1)

        lines = [title, "", *("".join(row).rstrip() for row in canvas)]
        if other:
            lines.extend(
                ["", "Other series", *(f"  {format_series(row)}" for row in other)]
            )
        return tuple(lines)

    # Compact / narrower terminal layout: East vs West clearly separated around NBA Finals.
    def conference_block(heading, r1, sf, cf):
        cols = [
            ["First round", *(format_series(row) for row in r1)],
            ["Semifinals", *(format_series(row) for row in sf)],
            ["Conf. finals", *(format_series(row) for row in cf)],
        ]
        cols = [col for col in cols if len(col) > 1]
        if not cols:
            return []
        block = [f"── ◆ {heading} ◆ " + "─" * max(0, width - len(heading) - 10)]
        if width >= len(cols) * 19:
            size = min(24, width // len(cols) - 1)
            framed = [
                (
                    (
                        ("╭◇" + "─" * (size - 4) + "◇╮")
                        if col[0] == "Conf. finals"
                        else ("╭" + "─" * (size - 2) + "╮")
                    ),
                    *(f"│ {line[:size - 4]:<{size - 4}} │" for line in col),
                    (
                        ("╰◇" + "─" * (size - 4) + "◇╯")
                        if col[0] == "Conf. finals"
                        else ("╰" + "─" * (size - 2) + "╯")
                    ),
                )
                for col in cols
            ]
            block.extend(
                " ".join(line.ljust(size) for line in row).rstrip()
                for row in zip_longest(*framed, fillvalue="")
            )
        else:
            for col in cols:
                block.append(f"  {col[0]}")
                block.extend(f"    {line}" for line in col[1:])
        return block

    lines = [title, ""]
    if has_conferences:
        lines.extend(
            conference_block("WESTERN CONFERENCE", west_r1, west_sf, west_cf)
        )
        if finals_row:
            box_w = min(width, max(28, len(format_series(finals_row)) + 12))
            inner = box_w - 2
            pad = " " * max(0, (width - box_w) // 2)
            lines.extend(
                [
                    "",
                    pad + "╔═✦" + "═" * max(0, inner - 4) + "✦═╗",
                    pad + "║" + "★ NBA FINALS ★"[:inner].center(inner) + "║",
                    pad
                    + "║"
                    + format_series(finals_row)[:inner].center(inner)
                    + "║",
                    *(
                        []
                        if not finals_champ
                        else [
                            pad
                            + "║"
                            + f"★ CHAMP: {finals_champ}"[:inner].center(inner)
                            + "║"
                        ]
                    ),
                    pad + "╚═✦" + "═" * max(0, inner - 4) + "✦═╝",
                    "",
                ]
            )
        lines.extend(
            conference_block("EASTERN CONFERENCE", east_r1, east_sf, east_cf)
        )
    if other:
        lines.extend(
            [
                "",
                "── Other series ──",
                *(f"  {format_series(row)}" for row in other),
            ]
        )
    return tuple(lines)
