"""Client-side checks for the ``"json"`` format and its ``json_options``.

The limits mirror the server's (``validateJsonOptions`` and
``parseUserJsonSchema`` in Maxun Cloud), so a mistake is reported before any
request is sent. A pydantic model class given as the schema is converted with
``model_json_schema()`` and reduced to the JSON Schema subset the server accepts.
Wrong types raise TypeError; wrong values and unknown keys raise ValueError.
"""

import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .types import JSON_PROMPT_MAX_LENGTH, JSON_SCHEMA_MAX_BYTES

JSON_OPTION_KEYS = ("prompt", "schema")

#: Keywords the server accepts in a JSON Schema (see ``JsonSchema``).
_SCHEMA_KEYWORDS = (
    "type", "properties", "items", "required", "enum", "description", "title", "format", "additionalProperties",
)
_REF = re.compile(r"^#/(?:\$defs|definitions)/(.+)$")


def _types_of(node: Mapping[str, Any]) -> List[str]:
    value = node.get("type")
    if isinstance(value, list):
        return list(value)
    return [value] if value else []


def _is_pydantic_model(value: Any) -> bool:
    return isinstance(value, type) and callable(getattr(value, "model_json_schema", None))


def simplify_schema(schema: Mapping[str, Any], field: str = "json_options.schema") -> Dict[str, Any]:
    """Reduce a generated JSON Schema (e.g. from pydantic) to the subset the
    server accepts: ``$ref``s are inlined, ``Optional`` unions become
    ``"type": [..., "null"]``, ``const`` becomes ``enum`` and unsupported
    keywords (``default``, ``minimum``, ``pattern``, ...) are dropped. Unions of
    different shapes cannot be expressed and raise ValueError."""
    defs: Dict[str, Any] = {**(schema.get("definitions") or {}), **(schema.get("$defs") or {})}

    def is_null(node: Any) -> bool:
        return isinstance(node, Mapping) and list(node.keys()) == ["type"] and _types_of(node) == ["null"]

    def walk(node: Any, path: str, seen: Sequence[str]) -> Any:
        if not isinstance(node, Mapping):
            return node
        current: Dict[str, Any] = dict(node)

        ref = current.get("$ref")
        if isinstance(ref, str):
            match = _REF.match(ref)
            name = match.group(1) if match else ""
            if not match or name not in defs:
                raise ValueError(f"{path} has a $ref ({ref}) that cannot be resolved.")
            if name in seen:
                raise ValueError(f"{path} is recursive ({name}); recursive schemas are not supported.")
            rest = {k: v for k, v in current.items() if k != "$ref"}
            return walk({**defs[name], **rest}, path, [*seen, name])

        all_of = current.get("allOf")
        if isinstance(all_of, list) and len(all_of) == 1:
            rest = {k: v for k, v in current.items() if k != "allOf"}
            return walk({**all_of[0], **rest}, path, seen)

        union = current.get("anyOf") or current.get("oneOf")
        if isinstance(union, list):
            rest = {k: v for k, v in current.items() if k not in ("anyOf", "oneOf")}
            branches = [walk(branch, path, seen) for branch in union]
            others = [b for b in branches if not is_null(b)]
            nullable = len(others) < len(branches)
            if len(others) == 1:
                merged = dict(others[0])
            elif others and all(isinstance(b, Mapping) and set(b.keys()) <= {"type"} for b in others):
                types: List[str] = []
                for b in others:
                    types.extend(t for t in _types_of(b) if t not in types)
                merged = {"type": types}
            else:
                raise ValueError(
                    f"{path} is a union of different shapes (anyOf/oneOf), which Maxun's JSON Schema subset cannot express."
                )
            if nullable:
                types = _types_of(merged)
                if types and "null" not in types:
                    merged["type"] = [*types, "null"]
            combined = {**merged, **rest}
            if "type" in merged:
                combined["type"] = merged["type"]
            return walk(combined, path, seen)

        if "const" in current and "enum" not in current:
            current["enum"] = [current["const"]]
        if current.get("nullable") is True:
            types = _types_of(current)
            if types and "null" not in types:
                current["type"] = [*types, "null"]

        out: Dict[str, Any] = {}
        for key in _SCHEMA_KEYWORDS:
            if key not in current or current[key] is None:
                continue
            value = current[key]
            if key == "properties" and isinstance(value, Mapping):
                out["properties"] = {
                    name: walk(child, f"{path}.properties.{name}", seen) for name, child in value.items()
                }
            elif key == "items":
                if isinstance(value, list):
                    raise ValueError(f"{path}.items is a tuple, which is not supported.")
                out["items"] = walk(value, f"{path}.items", seen)
            elif key == "additionalProperties":
                if isinstance(value, bool):
                    out["additionalProperties"] = value
            elif key == "type" and isinstance(value, list) and len(value) == 1:
                out["type"] = value[0]
            else:
                out[key] = value
        if isinstance(out.get("required"), list) and isinstance(out.get("properties"), Mapping):
            out["required"] = [name for name in out["required"] if name in out["properties"]]
            if not out["required"]:
                del out["required"]
        return out

    return walk(schema, field, [])


def resolve_json_schema(value: Any, field: str = "json_options.schema") -> Optional[Dict[str, Any]]:
    """Turn ``json_options["schema"]`` (a dict or a pydantic model class) into a
    plain JSON Schema dict and check its top level and size."""
    if value is None:
        return None
    if _is_pydantic_model(value):
        schema = simplify_schema(value.model_json_schema(), field)
    elif isinstance(value, Mapping):
        schema = dict(value)
    else:
        raise TypeError(
            f"{field} must be a JSON Schema dict or a pydantic model class, e.g. "
            "{'type': 'object', 'properties': {'price': {'type': 'number'}}}."
        )
    types = _types_of(schema) or (["object"] if schema.get("properties") else [])
    if "object" not in types or any(t not in ("object", "null") for t in types):
        raise ValueError(f'{field} must have "type": "object" at the top level.')
    if not isinstance(schema.get("properties"), Mapping) or not schema["properties"]:
        raise ValueError(f'{field} must list at least one property under "properties".')
    try:
        size = len(json.dumps(schema, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError) as e:
        raise TypeError(f"{field} must be plain JSON: {e}") from e
    if size > JSON_SCHEMA_MAX_BYTES:
        raise ValueError(f"{field} must be at most {JSON_SCHEMA_MAX_BYTES // 1024} KB.")
    return schema


def check_json_options(value: Any, field: str = "json_options") -> Optional[Dict[str, Any]]:
    """Check ``json_options`` and return the payload to send
    (``{"prompt"?, "schema"?}``), or ``None`` when none was given. The server
    checks the schema's keywords, depth and property count."""
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise TypeError(f'{field} must be a dict, e.g. {{"prompt": "Product name and price"}}.')
    unknown = [str(k) for k in value if k not in JSON_OPTION_KEYS]
    if unknown:
        raise ValueError(f"Unknown {field} key(s): {', '.join(unknown)}. Allowed: {', '.join(JSON_OPTION_KEYS)}.")
    prompt = value.get("prompt")
    if prompt is not None:
        if not isinstance(prompt, str):
            raise TypeError(f"{field}.prompt must be a string.")
        prompt = prompt.strip() or None
        if prompt and len(prompt) > JSON_PROMPT_MAX_LENGTH:
            raise ValueError(f"{field}.prompt must be at most {JSON_PROMPT_MAX_LENGTH} characters.")
    schema = resolve_json_schema(value.get("schema"), f"{field}.schema")
    if not prompt and not schema:
        raise ValueError(f'{field} needs a prompt, a schema or both, e.g. {{"prompt": "Product name and price"}}.')
    out: Dict[str, Any] = {}
    if prompt:
        out["prompt"] = prompt
    if schema:
        out["schema"] = schema
    return out


def check_json_format(
    formats: Optional[Sequence[str]], json_options: Any, field: str = "json_options"
) -> Optional[Dict[str, Any]]:
    """Check that the ``"json"`` format and ``json_options`` come together, as
    the server requires, and return the checked options."""
    wants_json = bool(formats) and "json" in formats  # type: ignore[operator]
    options = check_json_options(json_options, field)
    if wants_json and not options:
        raise ValueError(f'The "json" format needs {field}: a prompt or a schema (or both) saying what to extract.')
    if options and not wants_json:
        raise ValueError(f'{field} only applies with the "json" format; add "json" to formats.')
    return options


def check_json_for_cloud(client: Any, formats: Optional[Sequence[str]], json_options: Any) -> Optional[Dict[str, Any]]:
    """Cloud gating plus :func:`check_json_format`, shared by scrape, crawl and search."""
    if (formats and "json" in formats) or json_options is not None:
        client.require_cloud('JSON format (formats=["json"])')
    return check_json_format(formats, json_options)
