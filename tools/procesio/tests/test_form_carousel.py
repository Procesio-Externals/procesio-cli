"""The carousel (ui-builder 1.48+ / 0.197+, pinned by prod's front ends since 2026-11-16/17).

Built the way the designer saves it: `carousel` with `carousel-slide` children whose NAMES the
`slides` config lists, the `onSlideChangeEvents` slot (CAROUSEL_SLIDE_CHANGE), and the two function
configs (goToPreviousSlide / goToNextSlide) typed FUNCTION in the data model, so a script can call
them. Lints catch a carousel that would show nothing and a number outside the designer's range.
"""
from __future__ import annotations

import copy
import itertools

from tools.procesio import formlint
from tools.procesio.dto.form import addelement
from tools.procesio.dto.form import builder as fb


def _ctx():
    cnt = itertools.count(1)
    return {"new_id": lambda: f"00000000-0000-0000-0000-{next(cnt):012d}"}


def _config(**carousel):
    return {"name": "Gallery", "elements": [{
        "type": "carousel", "name": "gallery",
        "events": [{"on": "slidechange", "do": "js", "code": "console.log('slide')"}],
        "children": [
            {"type": "carousel-slide", "name": "first", "children": [
                {"type": "paragraph", "name": "p1", "label": "One"}]},
            {"type": "carousel-slide", "name": "second", "children": [
                {"type": "paragraph", "name": "p2", "label": "Two"}]},
        ], **carousel}]}


def _els(dto):
    return dto["Data"]["elements"]


def _cfg(el, key):
    return next((c for c in el["configs"] if c["key"] == key), None)


def _named(dto, name):
    return next(e for e in _els(dto) if (_cfg(e, "name") or {}).get("value") == name)


def test_a_carousel_lists_its_slides_and_parents_them():
    dto = fb.build(_config(), _ctx())
    car = _named(dto, "gallery")
    assert car["type"] == "carousel"
    assert _cfg(car, "slides")["value"] == ["first", "second"]
    for slide in ("first", "second"):
        el = _named(dto, slide)
        assert el["type"] == "carousel-slide" and el["parentId"] == car["id"]
    assert _named(dto, "p2")["parentId"] == _named(dto, "second")["id"]


def test_the_slide_change_event_goes_to_its_own_slot():
    car = _named(fb.build(_config(), _ctx()), "gallery")
    slot = _cfg(car, "onSlideChangeEvents")["value"]
    assert slot["events"][0]["type"] == "CAROUSEL_SLIDE_CHANGE"
    assert slot["events"][0]["action"] == "RUN_JAVASCRIPT"


def test_the_slide_functions_are_typed_function_in_the_data_model():
    dto = fb.build(_config(), _ctx())
    car = _named(dto, "gallery")
    fields = next(a for a in dto["Data"]["dataModel"]["attributes"] if a["name"] == "fields")
    sub = next(a for a in fields["attributes"] if a["id"] == car["id"])
    by_name = {a["name"]: a for a in sub["attributes"]}
    assert by_name["goToNextSlide"]["dataTypeId"] == fb._FUNCTION
    assert by_name["goToPreviousSlide"]["dataTypeId"] == fb._FUNCTION
    assert "slides" not in by_name                       # a list of names, like tabs


def test_golden_ranges_are_on_the_number_configs():
    golden = fb._golden("carousel")
    limits = {c["key"]: (c.get("min"), c.get("max")) for c in golden["configs"]}
    assert limits["autoplayInterval"] == (1, 60) and limits["transitionDuration"] == (0, 3000)


def test_a_clean_carousel_lints_clean():
    dto = fb.build(_config(), _ctx())
    assert formlint.lint_carousel(dto["Data"]) == []
    assert formlint.lint_config_ranges(dto["Data"]) == []


def test_lint_a_carousel_with_no_slide_and_a_slide_left_out_of_the_list():
    dto = fb.build(_config(), _ctx())
    data = copy.deepcopy(dto["Data"])
    car = next(e for e in data["elements"] if e["type"] == "carousel")
    _cfg(car, "slides")["value"] = ["first", "ghost"]
    found = formlint.lint_carousel(data)
    assert any("['second'] are not in its `slides` list" in f for f in found)
    assert any("['ghost'] that do not exist" in f for f in found)
    bare = {"elements": [e for e in data["elements"] if e["type"] == "carousel"]}
    assert any("has no slide" in f for f in formlint.lint_carousel(bare))


def test_lint_a_carousel_inside_another_carousel():
    # the designer refuses it (ui-builder 1.51 / 0.201 isCarouselInCarousel); the API save does not
    dto = fb.build(_config(), _ctx())
    data = copy.deepcopy(dto["Data"])
    outer = next(e for e in data["elements"] if e["type"] == "carousel")
    slide = next(e for e in data["elements"] if e["type"] == "carousel-slide")
    inner = copy.deepcopy(outer)
    inner["id"] = "inner-carousel"
    inner["parentId"] = slide["id"]
    _cfg(inner, "name")["value"] = "nested"
    data["elements"].append(inner)
    found = formlint.lint_carousel(data)
    assert any("carousel 'nested' sits inside carousel 'gallery'" in f for f in found)
    assert not any("'gallery' sits inside" in f for f in found)


def test_lint_a_number_outside_the_designer_range():
    dto = fb.build(_config(configs={"autoplayInterval": 90, "transitionDuration": 450}), _ctx())
    found = formlint.lint_config_ranges(dto["Data"])
    assert found == ["carousel 'gallery': autoplayInterval = 90 is outside 1..60, the range "
                     "the designer allows"]


def test_a_slide_added_to_a_live_carousel_is_registered_in_its_list():
    dto = fb.build(_config(), _ctx())
    live = {"id": "F1", "data": dto["Data"]}
    data = addelement.add_elements(live, [{"type": "carousel-slide", "name": "third"}],
                                   parent="gallery")
    car = next(e for e in data["elements"] if e["type"] == "carousel")
    assert _cfg(car, "slides")["value"] == ["first", "second", "third"]
