from typing import Callable, TypeVar
from pydantic import BaseModel

from backend.services.checkpoints import CheckpointStore

T = TypeVar("T", bound=BaseModel)


class PipelineOrchestrator:
    """Runs existing agent stages and reuses each stage's single saved artifact."""
    def __init__(self, checkpoints: CheckpointStore):
        self.checkpoints = checkpoints

    def run_model_stage(self, name: str, schema: type[T], function: Callable, *args, **kwargs) -> T:
        cached = self.checkpoints.load_json(name)
        if cached is not None:
            # Migrate artifacts from older versioned runs into the stable per-agent file.
            self.checkpoints.save_json(name, cached, f"{name}_restored", advance_checkpoint=False)
            print(f"[CACHE] {name}: restored saved output; skipping LLM call", flush=True)
            return schema.model_validate(cached)

        print(f"[START] {name}: invoking existing agent", flush=True)
        self.checkpoints.begin_stage(name)
        result = function(*args, **kwargs)
        if not isinstance(result, schema):
            raise TypeError(f"Stage {name} returned {type(result).__name__}; expected {schema.__name__}.")
        self.checkpoints.save_json(name, result.model_dump(mode="json"), f"{name}_completed")
        print(f"[DONE] {name}: output checkpointed", flush=True)
        return result
