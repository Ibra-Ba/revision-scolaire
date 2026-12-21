"""Data contracts shared by the generation worker."""

import math
from dataclasses import dataclass
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ClaimedGenerationRun:
    """Detached representation of a claimed generation run."""

    id: UUID
    worker_id: str
    attempt_count: int
    operation_type: str
    request_payload: dict[str, Any]



@dataclass(frozen=True, slots=True)
class GenerationExecutionResult:
    """Normalized result returned by a generation handler."""

    input_tokens: int
    output_tokens: int
    estimated_cost_eur: float | None = None

    def __post_init__(self) -> None:
        if type(self.input_tokens) is not int:
            raise TypeError("input_tokens must be an integer.")

        if type(self.output_tokens) is not int:
            raise TypeError("output_tokens must be an integer.")

        if self.input_tokens < 0:
            raise ValueError("input_tokens cannot be negative.")

        if self.output_tokens < 0:
            raise ValueError("output_tokens cannot be negative.")

        if self.estimated_cost_eur is None:
            return

        if isinstance(self.estimated_cost_eur, bool) or not isinstance(
            self.estimated_cost_eur, (int, float)
        ):
            raise TypeError("estimated_cost_eur must be a number.")

        if not math.isfinite(self.estimated_cost_eur):
            raise ValueError("estimated_cost_eur must be finite.")

        if self.estimated_cost_eur < 0:
            raise ValueError("estimated_cost_eur cannot be negative.")
