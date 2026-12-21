
import pytest

from worker.contracts import GenerationExecutionResult


@pytest.mark.parametrize(
    ("input_tokens", "output_tokens", "cost"),
    [
        (0, 0, 0.0),
        (100, 50, 0.001),
        (1500, 800, 0.002),
    ],
)
def test_generation_execution_result_accepts_valid_metrics(
    input_tokens,
    output_tokens,
    cost,
):
    result = GenerationExecutionResult(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost_eur=cost,
    )

    assert result.input_tokens == input_tokens
    assert result.output_tokens == output_tokens
    assert result.estimated_cost_eur == cost


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("input_tokens", -1),
        ("output_tokens", -1),
        ("input_tokens", 1.5),
        ("output_tokens", 2.5),
        ("input_tokens", True),
        ("output_tokens", False),
        ("input_tokens", "100"),
        ("output_tokens", "50"),
    ],
)
def test_generation_execution_result_rejects_invalid_tokens(
    field,
    value,
):
    metrics = {
        "input_tokens": 100,
        "output_tokens": 50,
        "estimated_cost_eur": 0.001,
    }
    metrics[field] = value

    with pytest.raises((TypeError, ValueError)):
        GenerationExecutionResult(**metrics)


@pytest.mark.parametrize(
    "cost",
    [
        -0.001,
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        "0.001",
    ],
)
def test_generation_execution_result_rejects_invalid_cost(cost):
    with pytest.raises((TypeError, ValueError)):
        GenerationExecutionResult(
            input_tokens=100,
            output_tokens=50,
            estimated_cost_eur=cost,
        )



def test_generation_execution_result_accepts_missing_cost():
    result = GenerationExecutionResult(
        input_tokens=100,
        output_tokens=200,
        estimated_cost_eur=None,
    )

    assert result.input_tokens == 100
    assert result.output_tokens == 200
    assert result.estimated_cost_eur is None
