from gujjarbot.periods import Period
from gujjarbot.render import leaderboard_text, member_text
from gujjarbot.store import Total

H = 3600


def rows_of(text):
    return [line for line in text.splitlines() if " pts   camera " in line]


def test_row_shows_points_camera_and_screen():
    text = leaderboard_text([Total(1, "Ayesha", 14 * H, 11 * H, 5 * H)], 1, "Ayesha")
    row = next(line for line in text.splitlines() if line.startswith("1."))
    assert row.split() == ["1.", "Ayesha", "14.0", "pts", "camera", "11h", "screen", "5h"]


def test_matches_the_layout_in_the_branding():
    totals = [
        Total(1, "Ayesha", 14 * H, 11 * H, 5 * H),
        Total(2, "Bilal", 9 * H + H // 2, 2 * H, 7 * H + H // 2),
        Total(3, "Hamza", 6 * H, 6 * H, 0),
    ]
    assert leaderboard_text(totals, 3, "Hamza") == (
        "```\n"
        "1. Ayesha   14.0 pts   camera 11h   screen 5h\n"
        "2. Bilal     9.5 pts   camera 2h    screen 7.5h\n"
        "3. Hamza     6.0 pts   camera 6h    screen 0h\n"
        "\n"
        "Hamza: #3, 6.0 pts\n"
        "```"
    )


def test_shows_ten_rows_and_the_viewers_own_rank():
    totals = [Total(i, f"Member{i}", (40 - i) * H, (40 - i) * H, 0) for i in range(1, 12)]
    totals.append(Total(12, "Adeel", 3 * H + H // 2, 3 * H + H // 2, 0))
    text = leaderboard_text(totals, 12, "Adeel")
    assert len(rows_of(text)) == 10
    assert "11." not in text
    assert "\n\nAdeel: #12, 3.5 pts" in text


def test_viewer_without_points():
    text = leaderboard_text([Total(1, "Ayesha", H, H, 0)], 2, "Adeel")
    assert "Adeel: no points yet" in text


def test_empty_leaderboard():
    assert leaderboard_text([], 1, "Adeel") == (
        "No points yet. Turn on your camera or share your screen in a study channel, and the first spot is yours."
    )


def test_awkward_names_do_not_break_the_layout():
    names = ["```hack```", "x" * 40, "two\nlines", "Ayesha", "\u202e", " "]
    totals = [Total(i, name, H, H, 0) for i, name in enumerate(names, 1)]
    text = leaderboard_text(totals, 99, "``` ```\nme")
    assert text.count("```") == 2
    assert "x" * 17 not in text
    assert "\u202e" not in text
    rows = rows_of(text)
    assert len(rows) == len(names)
    assert len({row.index("pts") for row in rows}) == 1


def test_wide_characters_take_two_columns():
    text = leaderboard_text([Total(1, "日本", H, H, 0), Total(2, "abcd", H, H, 0)], 1, "日本")
    wide, plain = rows_of(text)
    assert wide.index("pts") == plain.index("pts") - 2


def test_urdu_names_do_not_flip_the_numbers():
    # Left-to-right marks around the name keep the row in order, even if the
    # app picks a line's direction from its first letter.
    text = leaderboard_text([Total(1, "عائشہ", H, H, 0)], 1, "عائشہ")
    assert rows_of(text)[0].startswith("1. \u200eعائشہ\u200e ")
    assert "\n\u200eعائشہ\u200e: #1, 1.0 pts" in text


def test_member_text_lists_all_four_periods():
    ayesha, bilal = Total(1, "Ayesha", 2 * H, 2 * H, H), Total(2, "Bilal", 3 * H, 0, 3 * H)
    text = member_text(
        1, {Period.TODAY: [], Period.WEEK: [ayesha], Period.MONTH: [bilal, ayesha], Period.ALL: [bilal, ayesha]}
    )
    lines = text.splitlines()
    assert lines[0] == lines[-1] == "```"
    assert [line.split() for line in lines[1:-1]] == [
        ["Today", "0.0", "pts", "camera", "0h", "screen", "0h", "no", "rank", "texting", "0"],
        ["This", "week", "2.0", "pts", "camera", "2h", "screen", "1h", "#1", "texting", "0"],
        ["This", "month", "2.0", "pts", "camera", "2h", "screen", "1h", "#2", "texting", "0"],
        ["All", "time", "2.0", "pts", "camera", "2h", "screen", "1h", "#2", "texting", "0"],
    ]


def test_penalties_get_a_column_when_someone_has_one():
    text = leaderboard_text([Total(1, "Zainab", 14760, 17640, 0, 2880), Total(2, "Omar", H, H, 0)], 1, "Zainab")
    zainab, omar = rows_of(text)
    assert zainab.split()[1:4] == ["Zainab", "4.1", "pts"]
    assert zainab.endswith("texting -0.8")
    assert omar.endswith("texting 0")


def test_member_text_always_shows_penalties():
    text = member_text(1, {Period.TODAY: [], Period.ALL: [Total(1, "Zainab", 14760, 17640, 0, 2880)]})
    today, all_time = text.splitlines()[1:-1]
    assert today.endswith("texting 0")
    assert "texting -0.8" in all_time
