import io

import pytest
from PIL import Image, ImageChops, features

from gujjarbot.images import Board, Row, draw, first_letter, shown_name

VIEWER = Row(12, "Adeel", "3.5")


def rows(count, photo=None):
    return tuple(Row(rank, f"Member{rank}", f"{20 - rank}.0", photo=photo) for rank in range(1, count + 1))


def picture(board):
    data = draw(board)
    assert data.startswith(b"\x89PNG")
    return Image.open(io.BytesIO(data)).convert("RGB")


def board(*people, viewer=VIEWER):
    return Board("Credibility Points", "This week", tuple(people), viewer)


def photo(colour="red"):
    file = io.BytesIO()
    Image.new("RGB", (256, 256), colour).save(file, "PNG")
    return file.getvalue()


@pytest.mark.parametrize("count", [0, 1, 2, 3, 10])
def test_draws_any_number_of_people(count):
    assert picture(board(*rows(count))).width == 1600


def test_photos_are_shown():
    image = picture(board(*rows(10, photo("#00ff00"))))
    green = [pixel for pixel in image.get_flattened_data() if pixel == (0, 255, 0)]
    assert len(green) > 50_000


def test_a_broken_photo_is_like_no_photo():
    assert draw(board(*rows(4, b"not a picture"))) == draw(board(*rows(4)))


@pytest.mark.parametrize(
    "name, shown",
    [
        ("🔥Ali🔥", "Ali"),
        ("🔥🔥", "Member"),
        ("❤️", "Member"),
        ("", "Member"),
        ("two\nlines", "two lines"),
        ("عائشہ", "عائشہ"),
        ("Ali علی", "Ali علی"),
        ("Zoë", "Zoë"),
        ("\u202eAli", "Ali"),
        ("𝓐𝔂𝓮𝓼𝓱𝓪", "Ayesha"),
        ("Ａｌｉ", "Ali"),
        ("👨‍👩‍👧 Ali", "Ali"),
        ("محمد\u200cعلی", "محمد\u200cعلی"),
        ("\u200dعلی", "علی"),
    ],
)
def test_names_keep_only_what_can_be_drawn(name, shown):
    assert shown_name(name) == shown


@pytest.mark.parametrize("name", ["W" * 32, "ڈ" * 32])
def test_long_names_do_not_reach_the_numbers(name):
    short, long = (
        picture(board(*rows(3), Row(4, n, "5.4", "−0.3 texting"), viewer=Row(4, n, "5.4"))) for n in ("Ali", name)
    )
    # From the penalty note rightwards, the rows are the same.
    area = (980, 1000, 1600, 1130)
    assert ImageChops.difference(short.crop(area), long.crop(area)).getbbox() is None
    band = (1400, short.height - 150, 1600, short.height)
    assert ImageChops.difference(short.crop(band), long.crop(band)).getbbox() is None


def test_long_podium_names_stay_on_their_own_step():
    def podium(name):
        return picture(board(Row(1, "Ali", "9.0"), Row(2, name, "8.0"), Row(3, "Omar", "7.0")))

    area = (550, 300, 1600, 960)
    assert ImageChops.difference(podium("Ali").crop(area), podium("W" * 32).crop(area)).getbbox() is None


def test_urdu_letters_can_join():
    assert features.check("raqm") and features.check("fribidi")


def test_the_circle_shows_a_letter_even_if_the_name_starts_with_a_symbol():
    assert draw(board(Row(1, "_Ali", "1.0"))) != draw(board(Row(1, "_", "1.0")))
    assert first_letter("_.ali") == "A" and first_letter("...") == "."


def test_someone_without_a_rank_or_with_a_huge_one():
    for viewer in (Row(None, "Adeel", "no points yet"), Row(12345, "Adeel", "0.1")):
        assert picture(board(*rows(1), viewer=viewer)).width == 1600
