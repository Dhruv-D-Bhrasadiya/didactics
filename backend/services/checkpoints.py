import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class CheckpointStore:
    """Immutable versioned artifacts plus an atomic run-state checkpoint."""
    def __init__(self, run_dir: Path, run_id: str, problem_number: int, language: str):
        self.run_dir = Path(run_dir)
        self.run_id = run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.artifact_dir = self.run_dir / "artifacts"
        self.artifact_dir.mkdir(exist_ok=True)
        self.state_path = self.run_dir / "run_state.json"
        self.manifest_path = self.run_dir / "artifact_manifest.json"
        if not self.state_path.exists():
            self._write_state({"run_id": run_id, "problem_number": problem_number, "language": language,
                               "status": "running", "last_checkpoint": "created", "updated_at": self._now()})

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()

    def _write_state(self, state: dict):
        temp = self.state_path.with_suffix(".tmp")
        temp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        temp.replace(self.state_path)

    def state(self) -> dict:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _manifest(self) -> dict:
        return json.loads(self.manifest_path.read_text(encoding="utf-8")) if self.manifest_path.exists() else {"artifacts": []}

    def save_json(self, name: str, payload: Any, checkpoint: str, *, advance_checkpoint: bool = True) -> Path:
        content = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        manifest = self._manifest()
        prior = [item for item in manifest["artifacts"] if item["name"] == name]
        version = max((item["version"] for item in prior), default=0) + 1
        path = self.artifact_dir / f"{name}.v{version:03d}.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(content, encoding="utf-8")
        temp.replace(path)
        manifest["artifacts"].append({"name": name, "version": version, "sha256": digest,
                                      "path": str(path.relative_to(self.run_dir)), "checkpoint": checkpoint,
                                      "created_at": self._now()})
        self.manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if advance_checkpoint:
            state = self.state()
            state.update({"status": "running", "last_checkpoint": checkpoint, "updated_at": self._now()})
            self._write_state(state)
        return path

    def _latest_path(self, name: str) -> Path | None:
        records = [item for item in self._manifest()["artifacts"] if item["name"] == name]
        if not records:
            return None
        latest = max(records, key=lambda item: item["version"])
        return self.run_dir / latest["path"]

    def load_json(self, name: str):
        path = self._latest_path(name)
        if path is None or not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def save_text(self, name: str, content: str, checkpoint: str) -> Path:
        return self.save_json(name, {"content": content}, checkpoint)

    def load_text(self, name: str) -> str | None:
        value = self.load_json(name)
        return value.get("content") if isinstance(value, dict) else None

    def mark_failed(self, error: str):
        state = self.state()
        state.update({"status": "failed", "last_error": error[-4000:], "updated_at": self._now()})
        self._write_state(state)

    def mark_completed(self):
        state = self.state()
        state.update({"status": "completed", "last_checkpoint": "completed", "updated_at": self._now()})
        self._write_state(state)
