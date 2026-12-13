from datetime import date

from PIL import Image, ImageStat

from bot import countries, images
from bot.models import age_on, parse_dob
from tests.fake import jpeg


def test_country_lookup():
    assert countries.lookup("India") == ["IN"]
    assert countries.lookup("in") == ["IN"]
    assert countries.lookup("IND") == ["IN"]
    assert countries.lookup("usa") == ["US"]
    assert countries.lookup("U.K.") == ["GB"]
    assert countries.lookup("  bangladesh ") == ["BD"]
    assert countries.lookup("Türkiye") == ["TR"] and countries.lookup("turkey") == ["TR"]
    assert countries.lookup("russia") == ["RU"]
    assert "IN" in countries.lookup("indai") or countries.lookup("indai") == []
    assert countries.lookup("zz") == [] and countries.lookup("") == []


def test_country_names_and_flags():
    assert countries.label("IN") == "🇮🇳 India"
    assert countries.name("RU") == "Russia" and countries.name("XK") == "Kosovo"
    assert countries.name("ZZ") is None


def test_country_from_coordinates():
    assert countries.from_coordinates(22.57, 88.36) == "IN"      # Kolkata
    assert countries.from_coordinates(23.81, 90.41) == "BD"      # Dhaka
    assert countries.from_coordinates(52.52, 13.40) == "DE"      # Berlin
    assert countries.from_coordinates(-15.0, -140.0) is None     # middle of the Pacific


def test_birthdays():
    assert parse_dob("21/04/2000") == date(2000, 4, 21)
    assert parse_dob("1-2-1999") == date(1999, 2, 1)
    assert parse_dob("31.12.1990") == date(1990, 12, 31)
    assert parse_dob("29/02/2001") is None and parse_dob("2000/04/21") is None
    assert age_on(date(2000, 4, 21), date(2018, 4, 20)) == 17
    assert age_on(date(2000, 4, 21), date(2018, 4, 21)) == 18


def test_photo_levels_get_clearer(tmp_path):
    images.make_levels(jpeg(), tmp_path, 7, 1, 3.0, 1.4)
    spread = []
    for level in (images.STRONG, images.LIGHT, images.CLEAR):
        with Image.open(images.path(tmp_path, 7, 1, level)) as im:
            assert max(im.size) <= images.MAX_SIDE and im.format == "JPEG"
            spread.append(ImageStat.Stat(im.convert("L")).stddev[0])
    assert spread[0] < spread[1] < spread[2]                     # more blur, less contrast
    images.make_levels(jpeg(), tmp_path, 7, 2, 3.0, 1.4)
    images.prune(tmp_path, 7, 2)
    assert sorted(p.name for p in (tmp_path / "7").iterdir()) == ["v2-0.jpg", "v2-1.jpg", "v2-2.jpg"]
