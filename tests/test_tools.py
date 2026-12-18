import json

import pytest

from core.tools import ADD, Function, Pair, Registry, Tool


def test_registry():
    with pytest.raises(ValueError):
        Registry(ADD, ADD)
    assert (
        Registry(ADD).schemas()[0]["function"]["parameters"]["additionalProperties"]
        is False
    )


@pytest.mark.parametrize(
    "name,args,expected",
    [
        ("add", {"a": 1, "b": 2}, {"result": 3}),
        ("add", {"a": True, "b": 2}, {"error": "invalid_arguments"}),
        ("add", {"a": 1, "b": 2, "c": 3}, {"error": "invalid_arguments"}),
        ("other", {}, {"error": "tool_denied"}),
    ],
)
def test_execution(name, args, expected):
    assert (
        json.loads(
            Registry(ADD).execute(Function(name=name, arguments=json.dumps(args)))
        )
        == expected
    )


def test_limits():
    for run, error in [
        (lambda p: 1 / 0, "tool_failed"),
        (lambda p: "x" * 4097, "output_limit"),
    ]:
        assert error in Registry(Tool("t", "", Pair, run)).execute(
            Function(name="t", arguments='{"a":2,"b":4}')
        )
