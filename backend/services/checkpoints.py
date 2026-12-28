import json
import os
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AGENT_FILES = {
    "solver",
    "tracer",
    "pedagogy",
    "script",
    "teaching",
    "storyboard",
    "animator",
    "review",
}


class CheckpointStore:
    """Thread-safe durable store: one mutable artifact per stage and one run-state file."""
    def __init__(self, run_dir: Path, run_id: str, problem_number: int, language: str):
        self._lock = threading.RLock()
        self.run_dir = Path(run_dir).resolve()
        self.run_id = run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "agents").mkdir(exist_ok=True)
        self.state_path = self.run_dir / "run_state.json"
        if not self.state_path.exists():
            self._atomic_json(self.state_path, {
                "run_id": run_id,
                "problem_number": problem_number,
                "language": language,
                "status": "running",
                "current_stage": "created",
                "last_checkpoint": "created",
                "completed_stages": [],
                "stage_status": {},
                "animator_completed_scenes": [],
                "rendered_scenes": [],
                "solver_attempts": 0,
                "review_attempts": 0,
                "created_at": self._now(),
                "updated_at": self._now(),
            })
        self._migrate_legacy_run()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _atomic_json(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, indent=2, ensure_ascii=False, default=str)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def state(self) -> dict:
        with self._lock:
            return json.loads(self.state_path.read_text(encoding="utf-8"))

    def update_state(self, **changes) -> dict:
        with self._lock:
            state = self.state()
            state.update(changes)
            state["updated_at"] = self._now()
            self._atomic_json(self.state_path, state)
            return state

    def begin_stage(self, stage: str) -> None:
        with self._lock:
            state = self.state()
            state.setdefault("stage_status", {})[stage] = {"status": "running", "started_at": self._now()}
            state.update({"status": "running", "current_stage": stage, "updated_at": self._now()})
            self._atomic_json(self.state_path, state)

    def complete_stage(self, stage: str) -> None:
        with self._lock:
            state = self.state()
            state.setdefault("stage_status", {})[stage] = {"status": "completed", "completed_at": self._now()}
            completed = state.setdefault("completed_stages", [])
            if stage not in completed:
                completed.append(stage)
            state.update({
                "status": "running",
                "current_stage": stage,
                "last_checkpoint": stage,
                "updated_at": self._now(),
            })
            self._atomic_json(self.state_path, state)

    def _artifact_path(self, name: str) -> Path:
        if name in AGENT_FILES:
            return self.run_dir / "agents" / f"{name}.json"
        if name == "animation_source":
            return self.run_dir / "solution_video.py"
        if name == "render_log":
            return self.run_dir / "render.log"
        return self.run_dir / f"{name}.json"

    def _legacy_json(self, name: str):
        manifest_path = self.run_dir / "artifact_manifest.json"
        if not manifest_path.exists():
            return None
        legacy_names = [name]
        if name == "review":
            legacy_names.append("latest_review")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            matches = [item for item in manifest.get("artifacts", []) if item.get("name") in legacy_names]
            if not matches:
                return None
            latest = max(matches, key=lambda item: item.get("version", 0))
            path = self.run_dir / latest["path"]
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            return None
        return None

    def _migrate_legacy_run(self) -> None:
        """Move latest versioned outputs to stable paths, then remove timestamped history."""
        manifest = self.run_dir / "artifact_manifest.json"
        if manifest.exists():
            for name in (
                "problem", "solver", "teaching", "storyboard", "audio_manifest",
                "quality_report", "review", "animation_source", "last_failure",
            ):
                value = self._legacy_json(name)
                if value is None:
                    continue
                if name == "animation_source":
                    source = value.get("content") if isinstance(value, dict) else None
                    if isinstance(source, str):
                        target = self._artifact_path("animation_source")
                        target.write_text(source, encoding="utf-8")
                elif name == "last_failure":
                    error = value.get("error", "") if isinstance(value, dict) else ""
                    if error:
                        self.update_state(last_error=error)
                else:
                    self.save_json(name, value, f"{name}_migrated", advance_checkpoint=False)

        history_dir = self.run_dir / "agent_outputs"
        if history_dir.exists():
            shutil.rmtree(history_dir)
        artifacts_dir = self.run_dir / "artifacts"
        if artifacts_dir.exists():
            shutil.rmtree(artifacts_dir)
        if manifest.exists():
            manifest.unlink()

    def save_json(self, name: str, payload: Any, checkpoint: str, *, advance_checkpoint: bool = True) -> Path:
        with self._lock:
            path = self._artifact_path(name)
            self._atomic_json(path, payload)
            if advance_checkpoint:
                self.complete_stage(checkpoint)
            return path

    def load_json(self, name: str):
        with self._lock:
            path = self._artifact_path(name)
            if path.exists():
                try:
                    return json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
            return self._legacy_json(name)

    def save_text(self, name: str, content: str, checkpoint: str) -> Path:
        with self._lock:
            path = self._artifact_path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(path.suffix + ".tmp")
            temp.write_text(content, encoding="utf-8")
            os.replace(temp, path)
            self.complete_stage(checkpoint)
            return path

    def load_text(self, name: str) -> str | None:
        with self._lock:
            path = self._artifact_path(name)
            if path.exists():
                return path.read_text(encoding="utf-8")
            legacy = self._legacy_json(name)
            if isinstance(legacy, dict) and isinstance(legacy.get("content"), str):
                return legacy["content"]
            return None

    def mark_failed(self, error: str, stage: str | None = None) -> None:
        with self._lock:
            state = self.state()
            failed_stage = stage or state.get("current_stage", "unknown")
            state.setdefault("stage_status", {})[failed_stage] = {
                "status": "failed", "error": error[-4000:], "failed_at": self._now(),
            }
            state.update({
                "status": "failed",
                "failed_stage": failed_stage,
                "last_error": error[-4000:],
                "updated_at": self._now(),
            })
            self._atomic_json(self.state_path, state)

    def mark_completed(self) -> None:
        with self._lock:
            state = self.state()
            state.update({
                "status": "completed",
                "current_stage": "completed",
                "last_checkpoint": "completed",
                "updated_at": self._now(),
            })
            self._atomic_json(self.state_path, state)
