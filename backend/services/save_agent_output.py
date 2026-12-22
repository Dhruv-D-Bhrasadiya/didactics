from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from pydantic import BaseModel
import yaml

from backend.configs import GEMINI_MODEL


def _detect_code_lang(code: str) -> str:
    if "public class " in code or "System.out" in code:
        return "java"
    if "def " in code or "import " in code and ";" not in code:
        return "python"
    if "function " in code or "const " in code or "=>" in code:
        return "typescript"
    if "#include" in code:
        return "cpp"
    return ""


def _render_value(key: str, value: Any, level: int = 2) -> str:
    heading = "#" * min(level, 6)
    title = key.replace("_", " ").title()

    # 1. Nested Pydantic model
    if isinstance(value, BaseModel):
        lines = [f"{heading} {title}\n"]
        for k, v in value.model_dump(mode="python").items():
            lines.append(_render_value(k, v, level + 1))
        return "\n".join(lines)

    # 2. List of items (models, dicts, or primitives)
    if isinstance(value, list):
        if not value:
            return f"{heading} {title}\n\n_None_\n"
        lines = [f"{heading} {title}\n"]
        for idx, item in enumerate(value, 1):
            if isinstance(item, BaseModel):
                item = item.model_dump(mode="python")
            if isinstance(item, dict):
                # Pick a readable sub-heading if a name/title/tier exists
                label = (
                    item.get("approach_name")
                    or item.get("name")
                    or item.get("title")
                    or f"Item {idx}"
                )
                sub_h = "#" * min(level + 1, 6)
                lines.append(f"{sub_h} {idx}. {label}\n")
                for k, v in item.items():
                    lines.append(_render_value(k, v, level + 2))
            else:
                lines.append(f"- {item}")
        return "\n".join(lines)

    # 3. Dict
    if isinstance(value, dict):
        lines = [f"{heading} {title}\n"]
        for k, v in value.items():
            lines.append(_render_value(k, v, level + 1))
        return "\n".join(lines)

    # 4. Multiline string or code field
    text = str(value)
    if key == "code" or "\n" in text:
        lang = _detect_code_lang(text) if key == "code" else ""
        return f"**{title}:**\n\n```{lang}\n{text.strip()}\n```\n"

    # 5. Inline scalar
    return f"- **{title}:** `{text}`"


def save_any_schema_md(payload: BaseModel | list[BaseModel] | Any, *, run_id: str | None = None, out_dir: str = "agent_outputs",) -> Path:
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)

    # Normalize whether agent returned a single model or a list of models
    items = payload if isinstance(payload, list) else [payload]
    schema_names = sorted({type(item).__name__ for item in items})

    frontmatter_meta: dict[str, Any] = {
        "schema_types": schema_names,
        "item_count": len(items),
        "saved_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    if run_id:
        frontmatter_meta["run_id"] = run_id
    else:
        frontmatter_meta["run_id"] = GEMINI_MODEL

    # Hoist top-level scalar fields into frontmatter when saving a single model
    body_sections: list[str] = []
    for idx, item in enumerate(items, 1):
        data = item.model_dump(mode="python")
        if len(items) == 1:
            for k, v in data.items():
                if isinstance(v, (str, int, float, bool)) and "\n" not in str(v):
                    frontmatter_meta[k] = v
                else:
                    body_sections.append(_render_value(k, v, level=2))
        else:
            body_sections.append(f"## {type(item).__name__} #{idx}\n")
            for k, v in data.items():
                body_sections.append(_render_value(k, v, level=3))

    yaml_header = yaml.safe_dump(frontmatter_meta, sort_keys=False).strip()
    title = f"# {' / '.join(schema_names)}"
    document = f"---\n{yaml_header}\n---\n\n{title}\n\n" + "\n".join(body_sections).strip() + "\n"

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = "_".join(schema_names)
    stem = f"{stamp}_{slug}_{run_id}" if run_id else f"{stamp}_{slug}"

    file_path = directory / f"{stem}.md"
    file_path.write_text(document, encoding="utf-8")
    return file_path