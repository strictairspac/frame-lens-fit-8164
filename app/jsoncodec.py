import hashlib
import json

from app.errors import BusinessError

MAX_BODY = 1_048_576
MAX_RECORDS = 2000


def dump(value):
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          separators=(",", ":"))
    except (ValueError, TypeError, RecursionError) as error:
        raise BusinessError("Expected finite JSON values") from error


def digest(value):
    return hashlib.sha256(dump(value).encode("utf-8")).hexdigest()


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Repeated key: {key}")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def load(raw):
    try:
        return json.loads(raw, object_pairs_hook=unique_keys, parse_constant=invalid_constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise BusinessError("Malformed finite JSON") from error


def object_value(value, label="body"):
    if type(value) is not dict:
        raise BusinessError(f"{label} must be an object")
    return value


def integer(value, name, low=0, high=2**31 - 1):
    if type(value) is not int or not low <= value <= high:
        raise BusinessError(f"{name} must be an integer from {low} through {high}")
    return value


def text(value, name, maximum=120):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise BusinessError(f"{name} must have 1–{maximum} characters")
    if any(ord(letter) < 32 for letter in value):
        raise BusinessError(f"{name} contains a control character")
    return value.strip()
