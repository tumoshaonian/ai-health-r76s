import pytest

torch = pytest.importorskip("torch")

from health_model.torch_mlp import TabularRiskMLP


def test_torch_mlp_handles_missing_values() -> None:
    model = TabularRiskMLP(
        torch.tensor([1.0, 2.0]),
        torch.tensor([1.0, 2.0]),
        torch.tensor([1.0, 1.0]),
    )
    output = model(torch.tensor([[float("nan"), 2.0], [1.0, 3.0]]))
    assert output.shape == (2,)
    assert torch.isfinite(output).all()
    assert ((0 <= output) & (output <= 1)).all()
