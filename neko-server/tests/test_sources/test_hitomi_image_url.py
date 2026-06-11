"""Tests for gg.js parsing and image-URL construction."""
from __future__ import annotations

from pathlib import Path

from neko.sources.hitomi import GGContext, GalleryFile, parse_gg, image_url

FIXTURE = Path(__file__).parent / "fixtures" / "gg.js"


def test_parse_gg_extracts_codes_flag_prefix():
    gg = parse_gg(FIXTURE.read_text())
    assert gg.codes == {0, 1, 4259, 9999}
    # `var o = 0` -> flag is the boolean NOT of the raw int (node: context[1] = !rawIsSuffix1)
    assert gg.flag is True
    assert gg.prefix == "1730000000/"


def test_image_url_subdomain_and_path():
    # hash chosen so hash_code is deterministic:
    # hash_code = int(hash[-1] + hash[-3:-1], 16)
    # For hash ending in "...c4d": hash[-1]='d', hash[-3:-1]='4d'? No.
    # Use a concrete hash and compute expected from the same formula.
    gg = GGContext(codes={111}, flag=False, prefix="a/")
    f = GalleryFile(hash="abc111", name="01.jpg", width=800, height=1200, haswebp=True)
    # hash_code = int('1' + '11', 16) = int('111', 16) = 273
    # 273 in codes? no. flag False. (False == False) -> '2'? node: has(code)===flag ? '2':'1'
    # has==False, flag==False -> True -> '2'. subdomain 'w'+'2'='w2'
    url = image_url(f, gg)
    assert url == "https://w2.gold-usergeneratedcontent.net/a/273/abc111.webp"


def test_image_url_subdomain_one_when_xnor_false():
    gg = GGContext(codes={273}, flag=False, prefix="a/")
    f = GalleryFile(hash="abc111", name="01.jpg", width=1, height=1, haswebp=True)
    # has(273)==True, flag==False -> (True==False)->False -> '1'
    url = image_url(f, gg)
    assert url == "https://w1.gold-usergeneratedcontent.net/a/273/abc111.webp"
