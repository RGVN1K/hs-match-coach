import pytest

pytest.importorskip("PIL")
from PIL import Image

from hscoach.art import Art, tile_picture


def png(size=(256, 59), color=(200, 60, 40, 255)):
    from io import BytesIO
    out = BytesIO()
    Image.new("RGBA", size, color).save(out, "PNG")
    return out.getvalue()


def test_a_picture_is_downloaded_once_and_then_read_from_disk(tmp_path):
    asked = []
    art = Art(tmp_path, fetch=lambda url: asked.append(url) or png(), background=False)
    assert art.get("tile", "EX1_277") is None                   # not here yet: asked for
    assert art.get("tile", "EX1_277") is None and art.todo.qsize() == 1
    assert art.download(*art.todo.get())
    assert art.get("tile", "EX1_277").size == (256, 59)
    again = Art(tmp_path, fetch=lambda url: pytest.fail("went online"), background=False)
    assert again.get("tile", "EX1_277") is not None
    assert asked == ["https://art.hearthstonejson.com/v1/tiles/EX1_277.png"]


def test_a_failed_download_is_not_tried_again(tmp_path):
    def broken(url):
        raise OSError("offline")
    art = Art(tmp_path, fetch=broken, background=False)
    art.get("card", "EX1_277")
    assert not art.download(*art.todo.get())
    assert art.get("card", "EX1_277") is None and art.todo.empty()
    assert not list(tmp_path.rglob("*.part"))


def test_the_strip_fades_in_from_the_left():
    tile = Image.new("RGBA", (256, 59), (255, 255, 255, 255))
    strip = tile_picture(Image, tile, 200, 20, "#000000")
    assert strip.size == (200, 20)
    left, right = strip.getpixel((115, 10))[0], strip.getpixel((199, 10))[0]
    assert left < 60 < 150 < right
