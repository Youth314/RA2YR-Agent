"""The supported schema subset is checked before any Action reaches a port."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.actions import ACTIONS, by_name
from ra2yr_agent.actions.base import Action
from ra2yr_agent.actions.validation import check_schema, validate_schema, with_schema_validation


def object_schema(properties=None, **constraints):
    return {"type": "object", "properties": properties or {},
            "additionalProperties": False, **constraints}


class SchemaShapeTests(unittest.TestCase):
    def test_all_builtin_schemas_validate_without_mutation(self):
        for action in ACTIONS:
            if action.exposes_tool:
                with self.subTest(action=action.name):
                    before = copy.deepcopy(action.input_schema)
                    validate_schema(action.input_schema)
                    self.assertEqual(before, action.input_schema)

    def test_malformed_shapes_fail_at_startup(self):
        invalid = [True, [], {"type": "unknown"}, {"type": []},
                   {"type": ["integer", "integer"]}, {"type": [True]},
                   {"properties": []}, {"properties": {"x": False}},
                   {"required": "x"}, {"required": [1]}, {"required": ["x", "x"]},
                   {"additionalProperties": {}}, {"uniqueItems": 1},
                   {"items": []}, {"minItems": True}, {"maxItems": -1},
                   {"minLength": 1.5}, {"minimum": False}, {"maximum": "2"},
                   {"minimum": float("inf")}, {"maximum": float("nan")},
                   {"minimum": 3, "maximum": 2}, {"minLength": 3, "maxLength": 2},
                   {"minItems": 3, "maxItems": 2}, {"enum": []},
                   {"enum": [1, 1.0]}, {"oneOf": []}, {"anyOf": [True]},
                   {"description": 1}, {"title": []}, {"default": {"x": float("inf")}}]
        for schema in invalid:
            with self.subTest(schema=schema), self.assertRaises(ValueError):
                validate_schema(schema)

    def test_unknown_keywords_in_unused_optional_and_union_branches_fail(self):
        for schema in (object_schema({"unused": {"pattern": "x"}}),
                       object_schema({"unused": {"items": {"format": "x"}}}),
                       {"anyOf": [{}, {"$ref": "x"}]},
                       {"oneOf": [{}, {"not": {}}]},
                       {"additionalProperties": {"type": "string"}}):
            with self.subTest(schema=schema), self.assertRaises(ValueError):
                with_schema_validation(Action("test", input_schema=schema,
                                              invoke=lambda p, a: None))

    def test_cycles_and_non_json_schema_values_fail(self):
        cycle = {}
        cycle["default"] = cycle
        for schema in (cycle, {"default": object()}, {"properties": {1: {}}}):
            with self.subTest(schema=repr(schema)), self.assertRaises(ValueError):
                validate_schema(schema)


class ArgumentTests(unittest.TestCase):
    def assert_invalid(self, schema, arguments):
        with self.assertRaises(ValueError):
            check_schema(schema, arguments)

    def test_recursive_objects_arrays_and_constraints(self):
        schema = object_schema({"rows": {"type": "array", "minItems": 1, "maxItems": 2,
            "uniqueItems": True, "items": object_schema({
                "count": {"type": "integer", "minimum": 1, "maximum": 3},
                "label": {"type": "string", "minLength": 1, "maxLength": 3}},
                required=["count", "label"]) }}, required=["rows"])
        check_schema(schema, {"rows": [{"count": 2, "label": "abc"}]})
        for arguments in ({}, {"rows": []}, {"rows": [{"count": True, "label": "x"}]},
                          {"rows": [{"count": 0, "label": "x"}]},
                          {"rows": [{"count": 4, "label": "x"}]},
                          {"rows": [{"count": 1, "label": ""}]},
                          {"rows": [{"count": 1, "label": "long"}]},
                          {"rows": [{"count": 1, "label": "x", "extra": 1}]},
                          {"rows": [{"count": 1}]},
                          {"rows": [{"count": 1, "label": "x"}] * 2},
                          {"rows": [{"count": 1, "label": str(i)} for i in range(3)]}):
            with self.subTest(arguments=arguments):
                self.assert_invalid(schema, arguments)

    def test_json_equality_distinguishes_nested_booleans_and_numbers(self):
        schema = object_schema({"value": {"enum": [{"items": [1]}]}})
        check_schema(schema, {"value": {"items": [1.0]}})
        self.assert_invalid(schema, {"value": {"items": [True]}})
        schema = object_schema({"values": {"type": "array", "uniqueItems": True}})
        check_schema(schema, {"values": [{"x": [True]}, {"x": [1]}]})
        self.assert_invalid(schema, {"values": [{"x": [1]}, {"x": [1.0]}]})

    def test_nonfinite_and_non_json_values_rejected_even_without_constraints(self):
        cycle = []
        cycle.append(cycle)
        for value in (float("nan"), float("inf"), -float("inf"),
                      {"deep": [float("inf")]}, {1: "bad"}, object(), cycle):
            with self.subTest(value=repr(value)):
                self.assert_invalid({}, {"value": value})
        for arguments in (None, [], True, 1):
            self.assert_invalid({}, arguments)

    def test_unions_nullable_types_and_exactly_one(self):
        schema = object_schema({"x": {"type": ["integer", "null"]},
                                "y": {"anyOf": [{"enum": ["self"]}, {"type": "integer"}]}})
        check_schema(schema, {"x": None, "y": "self"})
        check_schema(schema, {"x": 2, "y": 0})
        self.assert_invalid(schema, {"x": True})
        self.assert_invalid(schema, {"y": False})
        self.assert_invalid({"oneOf": [{}, {}]}, {})

    def test_errors_echo_the_actual_value_and_json_type(self):
        action = by_name()["query_units"]
        action.validate({"owner": "0"})
        with self.assertRaisesRegex(ValueError, "owner must be"):
            action.validate({"owner": "no"})
        with self.assertRaisesRegex(ValueError, 'got boolean true'):
            action.validate({"owner": True})
        for owner in (0, "0", "self", None):
            with self.subTest(owner=owner):
                action.validate({"owner": owner})

    def test_custom_validation_is_preserved_and_runs_after_schema(self):
        calls = []
        def custom(arguments):
            calls.append(arguments)
            if arguments["x"] == 2:
                raise ValueError("custom restriction")
        original = Action("test", input_schema=object_schema({"x": {"type": "integer"}},
                          required=["x"]), invoke=lambda p, a: None, validate=custom)
        wrapped = with_schema_validation(original)
        wrapped.validate({"x": 1})
        self.assertEqual(calls, [{"x": 1}])
        with self.assertRaises(ValueError):
            wrapped.validate({"x": True})
        self.assertEqual(len(calls), 1)
        with self.assertRaisesRegex(ValueError, "custom restriction"):
            wrapped.validate({"x": 2})
        self.assertIs(original.validate, custom)

    def test_builtin_custom_validation_still_runs(self):
        with self.assertRaises(ValueError):
            by_name()["place_building"].validate({"type": "   "})
        with self.assertRaises(ValueError):
            by_name()["order_units"].validate({"action": "stop", "unit_ids": [1], "group": "a"})


if __name__ == "__main__":
    unittest.main()
