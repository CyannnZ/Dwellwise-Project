"""Explicit versioned price arithmetic. No bundled or assumed provider prices."""
from decimal import Decimal
from pydantic import Field
from ..schemas import DTO


class PriceSchedule(DTO):
    version: str = Field(min_length=1,max_length=80)
    input_per_million: Decimal = Field(ge=0,allow_inf_nan=False)
    cached_input_per_million: Decimal = Field(ge=0,allow_inf_nan=False)
    output_per_million: Decimal = Field(ge=0,allow_inf_nan=False)


def estimate_cost(schedule, input_tokens, output_tokens, cached_input_tokens=None):
    if schedule is None or input_tokens is None or output_tokens is None or cached_input_tokens is None:
        return None
    if any(type(value) is not int or value<0 for value in (input_tokens,output_tokens,cached_input_tokens)) or cached_input_tokens>input_tokens:
        raise ValueError('Invalid provider usage')
    return ((input_tokens-cached_input_tokens)*schedule.input_per_million+
            cached_input_tokens*schedule.cached_input_per_million+
            output_tokens*schedule.output_per_million)/Decimal(1000000)
