"""A form's public-link slug fits the server's length limit.

POST /api/CustomUrl/FormTemplate takes a slug of at most 32 characters (measured on
production): one character more is refused with the generic "Invalid request. Provided
resource is not able to be created or modified.". So:

1. a slug made from the form name (`publicUrl: true`) is cut at a word boundary to fit;
2. when the server still refuses it with those words (or as a duplicate), one shorter slug
   ending in the form id's first block is tried, reported as `slug_refused` / `slug_taken`;
3. a slug the caller chose is never changed, and one over the limit is refused before the
   form is saved (no HTTP call at all).

Every test runs against fakes: no live HTTP.
"""
from __future__ import annotations

import json

import pytest

from tools.procesio.dto.form import publicurl
from tools.procesio.errors import UsageError
from tools.procesio.tests.conftest import FakeResp, FakeSession
from tools.procesio.tests.test_form_create_gaps import FORMS, _Api, _call, _contact

MAX = publicurl.MAX_SLUG
LONG_NAME = "AATQA Customer onboarding request for the finance department"
LONG_SLUG = "aatqa-customer-onboarding-request-for-the-finance-department"


# -- 1. the name-derived slug --------------------------------------------------------------

def test_the_measured_limit_is_32():
    assert MAX == 32


def test_a_short_name_keeps_its_whole_slug():
    assert publicurl.slug("AATQA Contact") == "aatqa-contact"


def test_a_long_name_is_cut_at_a_word_boundary_under_the_limit():
    got = publicurl.slug(LONG_NAME)
    assert len(got) <= MAX
    assert LONG_SLUG.startswith(got) and LONG_SLUG[len(got)] == "-"   # no word is broken
    assert got == "aatqa-customer-onboarding"


def test_a_word_that_ends_exactly_at_the_limit_is_kept():
    text = "a" * 20 + "-" + "b" * 11 + "-tail"            # the 32nd character ends a word
    assert publicurl.trim(text) == "a" * 20 + "-" + "b" * 11


def test_one_long_word_is_cut_at_the_limit():
    assert publicurl.slug("x" * 50) == "x" * MAX


def test_a_boundary_that_would_leave_a_stub_is_ignored():
    text = "ab-" + "c" * 40                                # the only '-' is at position 2
    assert publicurl.trim(text) == ("ab-" + "c" * 40)[:MAX]


def test_underscore_is_a_word_boundary_too():
    text = "a" * 20 + "_" + "b" * 20
    assert publicurl.trim(text) == "a" * 20


def test_the_fallback_fits_and_ends_in_the_form_id_block():
    form_id = "0123abcd-0000-4000-8000-000000000001"
    got = publicurl.fallback_slug(publicurl.slug(LONG_NAME), form_id)
    assert len(got) <= MAX and got.endswith("-0123abcd")
    assert got == "aatqa-customer-0123abcd"               # the base cut at a word to fit
    assert publicurl.fallback_slug("aatqa-contact", form_id) == "aatqa-contact-0123abcd"


# -- 3. a slug the caller chose ------------------------------------------------------------

def test_an_explicit_slug_at_the_limit_is_taken_as_is():
    assert publicurl.requested_slug("a" * MAX, "ignored") == "a" * MAX


def test_an_explicit_slug_over_the_limit_is_refused_up_front():
    with pytest.raises(UsageError) as e:
        publicurl.requested_slug("a" * (MAX + 1), "ignored")
    assert f"{MAX + 1} characters" in str(e.value) and f"at most {MAX}" in str(e.value)
    assert "Invalid request" in str(e.value)


def test_form_create_with_a_too_long_slug_makes_no_call_at_all():
    api = _Api()
    with pytest.raises(UsageError):
        _call("form-create", ["--config", json.dumps(_contact(publicUrl="x" * (MAX + 1)))],
              FakeSession(responder=api))
    assert not any(m == "POST" for m, _ in api.calls)    # the form was not saved


# -- 2. the server ---------------------------------------------------------------------------

class _Limited(_Api):
    """The custom URL endpoint as measured: a slug over the limit is refused with the
    generic words; `refuse_first` refuses the first try whatever its length (a lower limit on
    another environment, or another rule behind the same words)."""

    def __init__(self, refuse_first=False, refuse_all=False, **kw):
        super().__init__(**kw)
        self.refuse_first, self.refuse_all, self.tried = refuse_first, refuse_all, []

    def __call__(self, method, url, kw):
        path = url.split("example.test", 1)[1]
        if method == "POST" and path == "/api/CustomUrl/FormTemplate":
            slug = kw["json"]["url"]
            self.tried.append(slug)
            if (len(slug) > MAX or self.refuse_all
                    or (self.refuse_first and len(self.tried) == 1)):
                self.calls.append((method, path))
                return FakeResp(400, [{"statusCode": 502, "value": publicurl.INVALID_WORDS,
                                       "target": "CustomUrl"}])
        return super().__call__(method, url, kw)


def test_a_long_named_form_gets_its_link_on_the_first_try():
    api = _Limited()
    out = _call("form-create", ["--config", json.dumps(_contact(name=LONG_NAME, publicUrl=True))],
                FakeSession(responder=api))
    check = out["validation"]["after_save"][0]
    assert api.tried == ["aatqa-customer-onboarding"]
    assert check["status"] == "created" and check["resolves"] is True
    assert check["link"] == f"{FORMS}/Tiny_1"
    assert "slug_refused" not in check and "slug_taken" not in check


def test_a_name_derived_slug_still_refused_falls_back_once():
    api = _Limited(refuse_first=True)
    out = _call("form-create", ["--config", json.dumps(_contact(name=LONG_NAME, publicUrl=True))],
                FakeSession(responder=api))
    check = out["validation"]["after_save"][0]
    want = f"aatqa-customer-{api.form_id[:8]}"
    assert api.tried == ["aatqa-customer-onboarding", want]
    assert check["status"] == "created" and check["slug"] == want
    assert check["slug_refused"] == "aatqa-customer-onboarding"
    assert "slug_taken" not in check


def test_the_fallback_is_tried_only_once():
    api = _Limited(refuse_all=True)
    out = _call("form-create", ["--config", json.dumps(_contact(name=LONG_NAME, publicUrl=True))],
                FakeSession(responder=api))
    check = out["validation"]["after_save"][0]
    assert len(api.tried) == 2
    assert out["created"] is True and check["status"] == "refused"
    assert check["error"] == publicurl.INVALID_WORDS
    assert any("32 characters" in w for w in out["warnings"])


def test_a_chosen_slug_refused_with_those_words_is_not_changed():
    api = _Limited(refuse_first=True)
    out = _call("form-create", ["--config", json.dumps(_contact(publicUrl="contact-us"))],
                FakeSession(responder=api))
    check = out["validation"]["after_save"][0]
    assert api.tried == ["contact-us"]
    assert check["status"] == "refused" and check["error"] == publicurl.INVALID_WORDS
    assert "slug_refused" not in check


def test_another_refusal_is_not_retried():
    api = _Api(refuse="Some other rule.")
    out = _call("form-create", ["--config", json.dumps(_contact(name=LONG_NAME, publicUrl=True))],
                FakeSession(responder=api))
    check = out["validation"]["after_save"][0]
    assert [c for c in api.calls if c == ("POST", "/api/CustomUrl/FormTemplate")] == [
        ("POST", "/api/CustomUrl/FormTemplate")]
    assert check["status"] == "refused" and check["error"] == "Some other rule."


# -- 4. names with diacritics and names that are route words -------------------------------

@pytest.mark.parametrize("name, want", [
    ("Înscriere participanți", "inscriere-participanti"),       # Romanian, comma below
    ("Înscriere participanţi", "inscriere-participanti"),       # the cedilla spelling
    ("Cerere de rambursare a cheltuielilor ȘȚ", "cerere-de-rambursare-a"),
    ("Straße Größe", "strasse-grosse"),
    ("Smørrebrød Łódź Æble", "smorrebrod-lodz-aeble"),
    ("Café Crème", "cafe-creme"),
    ("İstanbul ısı", "istanbul-isi"),
])
def test_diacritics_are_folded_to_the_base_letter_not_dropped(name, want):
    assert publicurl.slug(name) == want


def test_a_name_with_no_latin_letters_still_gets_a_slug():
    assert publicurl.slug("Форма") == "form"


@pytest.mark.parametrize("name", ["API", "Internal", "health", "  Api  "])
def test_a_name_that_is_a_route_word_gets_a_suffix(name):
    got = publicurl.slug(name)
    assert got == f"{name.strip().lower()}-form"
    assert publicurl.requested_slug(True, name) == got


def test_a_route_word_inside_a_longer_name_is_left_alone():
    assert publicurl.slug("API keys request") == "api-keys-request"


def test_an_explicit_route_word_is_still_refused():
    with pytest.raises(UsageError):
        publicurl.requested_slug("api", "ignored")


def test_form_create_posts_the_folded_slug():
    api = _Limited()
    out = _call("form-create", ["--config", json.dumps(
        _contact(name="Înscriere participanți", publicUrl=True), ensure_ascii=False)],
        FakeSession(responder=api))
    assert api.tried == ["inscriere-participanti"]
    assert out["validation"]["after_save"][0]["status"] == "created"


def test_form_create_for_a_form_named_api_posts_a_safe_slug():
    api = _Limited()
    out = _call("form-create", ["--config", json.dumps(_contact(name="API", publicUrl=True))],
                FakeSession(responder=api))
    assert api.tried == ["api-form"]
    assert out["validation"]["after_save"][0]["status"] == "created"
