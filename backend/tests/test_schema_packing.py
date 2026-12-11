"""Schema compaction must drop annotations only, never model field names."""
import unittest

from backend.app.agent.contracts import ModelAnswer, PendingChange
from backend.app.agent.packing import compact_schema, strict_output_schema


def property_sets(schema):
    """{definition name: property names} for every object schema under $defs plus the root."""
    found = {'<root>': set(schema.get('properties', {}))}
    for name, definition in schema.get('$defs', {}).items():
        if 'properties' in definition:
            found[name] = set(definition['properties'])
    return found


class SchemaPackingTests(unittest.TestCase):
    def test_field_named_description_survives(self):
        schema = strict_output_schema(ModelAnswer.model_json_schema())
        custom = schema['$defs']['CustomCondition']
        self.assertEqual(set(custom['properties']), {'label', 'description'})
        self.assertEqual(set(custom['required']), {'label', 'description'})

    def test_every_model_property_survives_compaction(self):
        original = ModelAnswer.model_json_schema()
        self.assertEqual(property_sets(strict_output_schema(original)), property_sets(original))

    def test_annotations_are_still_removed(self):
        compacted = compact_schema({'title': 'T', 'description': 'D', 'type': 'object',
                                    'properties': {'title': {'type': 'string', 'title': 'Title', 'default': 'x'},
                                                   'description': {'type': 'string', 'description': 'doc'}}})
        self.assertEqual(compacted, {'type': 'object', 'properties': {'title': {'type': 'string'},
                                                                      'description': {'type': 'string'}}})

    def test_schema_conforming_custom_condition_validates(self):
        # What the strict schema now allows is exactly what the host accepts.
        PendingChange.model_validate({'field': 'custom:personal_monthly_cap', 'operation': 'set', 'kind': 'hard', 'scope': None,
                                      'value': {'label': 'Personal share', 'description': 'At most $1,600 per month for the user'}})

    def test_tool_parameter_schemas_keep_their_fields(self):
        from backend.app.tools.registry import REGISTRY
        for name, spec in REGISTRY.items():
            model = getattr(spec, 'input_model', None)
            if model is None:
                continue
            with self.subTest(tool=name):
                original = model.model_json_schema()
                self.assertEqual(property_sets(compact_schema(original)), property_sets(original))


class TraceFieldTests(unittest.TestCase):
    def test_root_errors_keep_their_type_and_paths_never_carry_values(self):
        from pydantic import ValidationError
        from backend.app.agent.loop import trace_fields
        try:
            ModelAnswer.model_validate_json('{"answer": "truncated')
        except ValidationError as error:
            fields = ['.'.join(str(p) for p in e['loc']) if e['loc'] else 'root:' + e['type'] for e in error.errors()]
        self.assertEqual(trace_fields({'fields': fields}), ['root:json_invalid'])
        self.assertEqual(trace_fields({'fields': ['pending_changes.4.value', 'answer.Some User Text', 'x y z']}),
                         ['pending_changes.4.value', 'answer'])


class SerializedAnswerTests(unittest.TestCase):
    def test_leading_source_link_is_prose(self):
        from backend.app.agent.loop import serialized
        self.assertFalse(serialized('[StreetEasy 2026 年 10 月数据](https://streeteasy.com/blog/data-dashboard/) 显示中位数 2,700 美元。'))
        self.assertFalse(serialized('  [Source](http://example.com) says so.'))
        self.assertFalse(serialized('从 [StreetEasy](https://streeteasy.com/) 看。'))

    def test_raw_json_and_code_are_rejected(self):
        from backend.app.agent.loop import serialized
        for text in ('{"answer": "x"}', '[{"a": 1}]', '["a", "b"]', '[]', '答案：```json\n{}\n```', '[not a link] text'):
            with self.subTest(text=text):
                self.assertTrue(serialized(text))


if __name__ == '__main__':
    unittest.main()
