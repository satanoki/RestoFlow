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
    return result
