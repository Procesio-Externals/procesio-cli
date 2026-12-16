"""`<component>-create` / `<component>-edit` must say where the config format is written.

Their --help and the generated manual showed neither the schema nor a pointer to it, so an
agent learned the shape of --config from validation errors, one layer per attempt. The
pointer goes in the --config help and at the START of the description, because the manual
keeps only the first ~160 characters of a description.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pytest

from tools.procesio.dto import registry
from tools.procesio.handlers import dto_actions

MANUAL_CHARS = 160      # scripts/build-tool-skill.py MAX_DESC


@pytest.mark.parametrize("component", sorted(registry.all_components()))
@pytest.mark.parametrize("verb", ["create", "edit"])
def test_help_and_description_point_to_the_component_reference(component, verb):
    doc = f"tools/procesio/dto/{component}/description.md"
    defn = dto_actions.ACTIONS[f"{component}-{verb}"]
    p = argparse.ArgumentParser()
    defn.add_args(p)
    config_help = next(a.help for a in p._actions if a.dest == "config")
    assert doc in config_help and "config.schema.json" in config_help
    assert doc in " ".join(defn.description.split())[:MANUAL_CHARS]


@pytest.mark.parametrize("component", sorted(registry.all_components()))
def test_the_reference_it_points_to_exists(component):
    root = Path(dto_actions.__file__).resolve().parents[3]
    assert (root / "tools" / "procesio" / "dto" / component / "description.md").is_file()
    assert (root / "tools" / "procesio" / "dto" / component / "config.schema.json").is_file()


def test_the_first_example_in_the_process_reference_builds():
    """The reference is what --help sends a caller to, and its first example is what they copy.
    It named an input the action does not have, so a copied config was refused."""
    from tools.procesio.dto.process import builder as pb

    text = (pb.DIR / "description.md").read_text(encoding="utf-8")
    config = json.loads(re.search(r"```json\n(.*?)\n```", text, re.S).group(1))
    dto = pb.build(config, {})
    concat = next(a for a in dto["Actions"] if a["ActionName"] not in ("Start", "Stop"))
    assert len(concat["Parameters"]) == len(config["actions"][0]["params"])
