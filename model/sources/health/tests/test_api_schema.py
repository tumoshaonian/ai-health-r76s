import pytest
from pydantic import ValidationError

from health_model.api import HealthInput, input_frame


def test_input_range_and_schema() -> None:
    record = HealthInput(age=45, gender=1, sbp=120)
    frame = input_frame(record)
    assert frame.loc[0, "age"] == 45
    assert frame.loc[0, "sbp"] == 120
    with pytest.raises(ValidationError):
        HealthInput(age=5)
    with pytest.raises(ValidationError):
        HealthInput(age=45, unknown_field=1)
    with pytest.raises(ValidationError):
        HealthInput(age=45, gender=1.5)
    with pytest.raises(ValidationError):
        HealthInput(age=45, smoking_current=0.5)
