def response_projections(result, generator, request, public):
    schemas = result.get("components", {}).get("schemas", {})
    # Empty categories or items without variants have identical shapes in both roles.
    category = schemas.get("CatalogCategory")
    if category and "oneOf" in category:
        category["anyOf"] = category.pop("oneOf")
    for name, field in (("FloorResponse", "order"), ("SaleResponse", "payment"), ("HistoryDetail", "payment")):
        property_schema = schemas.get(name, {}).get("properties", {}).get(field, {})
        if property_schema.get("nullable") and "allOf" in property_schema:
            # OpenAPI 3.0 nullable does not relax an allOf reference's object type.
            property_schema.pop("nullable")
            property_schema["anyOf"] = [
                {"allOf": property_schema.pop("allOf")},
                {"type": "object", "nullable": True, "enum": [None]},
            ]
    describe_command_bodies(result["paths"], schemas)
    return result


def describe_command_bodies(paths, schemas):
    # DRF infers every PATCH field as optional. These commands validate the entire submitted body.
    commands = (
        ("/api/orders/", "post"),
        ("/api/orders/{order_id}/lines/{line_no}/", "patch"),
        ("/api/employees/{employee_id}/", "patch"),
    )
    for path, method in commands:
        operation = paths.get(path, {}).get(method)
        if not operation:
            continue
        body = operation["requestBody"]
        body["required"] = True
        reference = body["content"]["application/json"]["schema"]["$ref"]
        schema = schemas[reference.rsplit("/", 1)[-1]]
        schema["additionalProperties"] = False
        if method == "post":
            schema["oneOf"] = [
                {"title": "Зал, официант", "required": ["table_id"], "not": {"required": ["responsible_id"]},
                 "properties": {"channel": {"enum": ["DINE_IN"]}}},
                {"title": "Зал, администратор POS", "required": ["table_id", "responsible_id"],
                 "properties": {"channel": {"enum": ["DINE_IN"]}}},
                {"title": "Навынос в POS", "required": ["channel"], "maxProperties": 1,
                 "properties": {"channel": {"enum": ["TAKEAWAY"]}}},
            ]
        elif "version" in schema["properties"]:
            schema["required"] = ["version"]
            schema["minProperties"] = 2
            schema["not"] = {"required": ["quantity"], "properties": {"quantity": {"enum": [0]}},
                             "minProperties": 3}
        else:
            schema["minProperties"] = 1
            schema["properties"]["display_name"]["minLength"] = 1
            schema["properties"]["display_name"]["pattern"] = r"\S"
    if "ModifierInput" in schemas:
        schemas["ModifierInput"]["additionalProperties"] = False
