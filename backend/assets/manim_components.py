"""Shared visual primitives for consistent Didactics Manim videos."""
from __future__ import annotations

from manim import *
import manim_code_blocks as code_blocks

BACKGROUND = "#000000"
DATA_STRUCTURE = "#FFFFFF"
CURRENT = "#FACC15"
CONFIRMED = "#22C55E"
REJECTED = "#EF4444"


def make_code_block(source: str, language: str = "Python"):
    """Create syntax-highlighted code using manim-code-blocks-redux."""
    aliases = {
        "python": ("Python",), "java": ("Java",), "c": ("C",),
        "c++": ("Cpp", "CPlusPlus", "Cplusplus"),
        "javascript": ("JavaScript", "Javascript"),
        "typescript": ("TypeScript",), "go": ("Go",), "rust": ("Rust",),
        "lua": ("Lua",),
    }
    key = language.strip().lower()
    language_class = None
    for candidate in aliases.get(key, ("Python",)):
        language_class = getattr(code_blocks, candidate, None)
        if language_class is not None:
            break
    if language_class is None:
        raise ValueError(f"Unsupported manim-code-blocks-redux language preset: {language}")
    return code_blocks.CodeBlock(source, language=language_class)


def make_state_badge(text: str, state: str = "current", font_size: int = 20):
    colors = {"current": CURRENT, "confirmed": CONFIRMED, "rejected": REJECTED}
    color = colors.get(state, CURRENT)
    label = Text(text, font_size=font_size, color=color)
    plate = RoundedRectangle(corner_radius=0.12, width=max(1.2, label.width + 0.36),
                             height=label.height + 0.24, stroke_color=color,
                             fill_color=BACKGROUND, fill_opacity=1)
    label.move_to(plate.get_center())
    return VGroup(plate, label)


def make_data_node(label: str, radius: float = 0.34):
    circle = Circle(radius=radius, color=DATA_STRUCTURE, stroke_width=2.0)
    text = Text(str(label), color=DATA_STRUCTURE, font_size=22).move_to(circle.get_center())
    return VGroup(circle, text)


def make_pointer(label: str, color: str = CURRENT):
    arrow = Arrow(ORIGIN, DOWN * 0.55, color=color, buff=0)
    tag = Text(label, color=color, font_size=18).next_to(arrow, UP, buff=0.06)
    return VGroup(arrow, tag)
