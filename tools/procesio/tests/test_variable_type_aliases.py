"""`variable-add --data-type` / `variable-set-type --data-type` aliases.

An agent asked for a Double variable with `number` and was refused: the help text listed
string, integer, boolean, json, object, file, date, datetime, guid, and nothing fractional.
The words it reaches for map onto the platform's types, the same way the process builder's
`type:` already does (dto/refdata.py), so a variable added surgically gets the type a config
would have given it.
"""
from __future__ import annotations

import argparse

import pytest

from tools.procesio.dto import refdata
from tools.procesio.flowmodel import nodeparam
from tools.procesio.handlers import nodeparams

DOUBLE = "0317bfee-b2f5-4bde-bfe8-121212121213"
FLOAT = "0317bfee-b2f5-4bde-bfe8-121212121212"


@pytest.mark.parametrize("alias", ["double", "Double", "number", "decimal"])
def test_fractional_aliases_mean_double(alias):
    assert nodeparam.resolve_data_type(alias) == DOUBLE


def test_float_stays_float():
    assert nodeparam.resolve_data_type("float") == FLOAT


@pytest.mark.parametrize("alias", ["number", "int", "bool", "text", "uuid", "integer", "string"])
def test_the_surgical_and_the_builder_alias_agree(alias):
    """`type: <alias>` in a process config and `--data-type <alias>` give the same GUID."""
    assert nodeparam.resolve_data_type(alias) == refdata.primitive_type_id(alias)


def test_an_unknown_alias_names_the_known_ones():
    with pytest.raises(ValueError, match="number"):
        nodeparam.resolve_data_type("money")


def test_variable_add_gets_the_double_guid():
    flow = {"variables": []}
    var = nodeparam.add_variable(flow, "score", "number", "process")
    assert var["dataType"] == DOUBLE


def test_variable_set_type_resolves_an_alias_instead_of_writing_it_raw():
    flow = {"variables": [{"id": "v1", "name": "score", "type": 20,
                           "dataType": "0317bfee-b2f5-4bde-bfe8-121212121211"}]}
    var = flow["variables"][0]
    nodeparam.set_variable_type(flow, var, "decimal")
    assert var["dataType"] == DOUBLE


@pytest.mark.parametrize("action", ["variable-add", "variable-set-type"])
def test_the_help_lists_the_fractional_aliases(action):
    p = argparse.ArgumentParser()
    nodeparams.ACTIONS[action].add_args(p)
    helptext = next(a.help for a in p._actions if a.dest == "data_type")
    assert "double" in helptext and "number" in helptext and "decimal" in helptext
