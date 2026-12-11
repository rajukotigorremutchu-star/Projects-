import pytest

from schemaevo.infer import SchemaInferer, infer_schema, json_type, normalize_types, parent_path


def test_json_type_distinguishes_bool_from_int():
    assert json_type(True) == "boolean"
    assert json_type(1) == "integer"
    assert json_type(1.0) == "number"
    assert json_type(None) == "null"
    assert json_type([]) == "array"
    assert json_type({}) == "object"
    with pytest.raises(TypeError):
        json_type(object())


def test_parent_path():
    assert parent_path("a") == ""
    assert parent_path("a.b.c") == "a.b"
    assert parent_path("items[]") == "items"
    assert parent_path("items[].sku") == "items[]"


def test_normalize_widens_integer_and_number():
    assert normalize_types(["integer", "number", "string"]) == ["number", "string"]
    assert normalize_types(["string", "boolean"]) == ["boolean", "string"]


def test_required_optional_and_nullable():
    schema = infer_schema([{"a": 1, "b": "x"}, {"a": None}])
    a, b = schema["fields"]["a"], schema["fields"]["b"]
    assert a == {"types": ["integer"], "required": True, "nullable": True, "present": 2, "nulls": 1}
    assert b["required"] is False and b["nullable"] is False
    assert schema["records"] == 2


def test_nested_required_is_relative_to_parent_object():
    schema = infer_schema([{"s": {"city": "X"}}, {"other": 1}, {"s": {"city": "Y", "zip": "1"}}])
    fields = schema["fields"]
    assert fields["s"]["required"] is False
    assert fields["s.city"]["required"] is True  # present in every "s" object
    assert fields["s.zip"]["required"] is False


def test_null_parent_does_not_make_children_optional():
    schema = infer_schema([{"s": {"c": 1}}, {"s": None}])
    assert schema["fields"]["s.c"]["required"] is True
    assert schema["fields"]["s"]["nullable"] is True


def test_array_elements_and_their_fields():
    schema = infer_schema([{"items": [{"sku": "A", "qty": 1}, {"sku": "B"}]}, {"items": []}])
    fields = schema["fields"]
    assert fields["items[]"]["types"] == ["object"]
    assert fields["items[].sku"]["required"] is True
    assert fields["items[].qty"]["required"] is False


def test_mixed_types_are_kept_as_union():
    schema = infer_schema([{"v": 1}, {"v": "one"}, {"v": 2.5}])
    assert schema["fields"]["v"]["types"] == ["number", "string"]


def test_inferer_rejects_non_objects():
    with pytest.raises(TypeError):
        SchemaInferer().add([1, 2])


def test_inference_is_order_independent_for_sorted_output():
    records = [{"b": 1, "a": {"y": 1, "x": 2}}, {"a": {"x": 3}}]
    assert infer_schema(records) == infer_schema(list(reversed(records)))
    assert list(infer_schema(records)["fields"]) == ["a", "a.x", "a.y", "b"]
