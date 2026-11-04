"""Protect the reviewed unittest cohort while allowing additional tests."""
import json
from collections import Counter


def read_cohort(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if (type(value) is not dict
            or set(value) != {"schema", "test_ids"}
            or value["schema"] != "bioplatform.offline-cohort.v1"):
        raise ValueError("Invalid test cohort manifest")
    expected = value["test_ids"]
    if (type(expected) is not list or not expected
            or any(type(item) is not str or not item.strip() for item in expected)
            or len(set(expected)) != len(expected)):
        raise ValueError("Invalid test cohort IDs")
    return expected


def require_cohort(actual_ids, expected_ids):
    actual, expected = list(actual_ids), list(expected_ids)
    if not expected or len(set(expected)) != len(expected):
        raise ValueError("Expected test cohort must be nonempty and unique")
    if any(count != 1 for count in Counter(actual).values()):
        raise ValueError("Duplicate discovered test IDs")
    missing = set(expected) - set(actual)
    if missing:
        raise ValueError("Reviewed tests missing: " + ", ".join(sorted(missing)))
    return len(actual)
