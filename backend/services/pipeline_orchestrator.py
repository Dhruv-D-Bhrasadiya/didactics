from typing import Callable, TypeVar
from pydantic import BaseModel

from backend.services.checkpoints import CheckpointStore

T = TypeVar("T", bound=BaseModel)


class PipelineOrchestrator:
    """Runs existing agent stages, reuses completed artifacts, and checkpoints each hand-off."""
    def __init__(self, checkpoints: CheckpointStore):
        self.checkpoints = checkpoints

    def run_model_stage(self, name: str, schema: type[T], function: Callable, *args, **kwargs) -> T:
        cached = self.checkpoints.load_json(name)
        if cached is not None:
            return schema.model_validate(cached)
        result = function(*args, **kwargs)
        if not isinstance(result, schema):
            raise TypeError(f"Stage {name} returned {type(result).__name__}; expected {schema.__name__}.")
        self.checkpoints.save_json(name, result.model_dump(mode="json"), name)
        return result

    def run_value_stage(self, name: str, function: Callable, *args, **kwargs):
        cached = self.checkpoints.load_json(name)
        if cached is not None:
            return cached
        result = function(*args, **kwargs)
        self.checkpoints.save_json(name, result, name)
        return result
