"""The TYPE_MISMATCH hint must not claim more than was measured.

It used to say "the BE validator rejects the same mismatch on save" for every mismatch. The
back end accepted a list variable bound into a Node `Code` input typed Object, and the
process ran, so an agent was sent to retype a variable that worked.
"""
from __future__ import annotations

from tools.procesio.flowmodel import fevalidation as fev

OBJ, JSON_T, INT, NUM = "obj", "json", "int", "num"
DT = {OBJ: {"id": OBJ, "name": "Object"}, JSON_T: {"id": JSON_T, "name": "Json"},
      INT: {"id": INT, "name": "integer"}, NUM: {"id": NUM, "name": "number"}}


def test_a_node_code_input_is_called_advisory():
    hint = fev._type_hint({"type": "code-editor", "label": "Code", "dataTypeId": OBJ},
                          {"scalar": [], "list": [{"id": JSON_T}]}, DT)
    assert "binds list<Json>" in hint and "Advisory" in hint
    assert "rejects the same" not in hint and "accepts this binding" in hint


def test_another_property_points_at_the_back_end_result_instead_of_asserting_it():
    hint = fev._type_hint({"type": "number", "label": "Response Status", "dataTypeId": INT},
                          {"scalar": [{"id": NUM}], "list": []}, DT)
    assert "binds number" in hint and "expects integer" in hint
    assert "rejects the same" not in hint and "validation.be" in hint
