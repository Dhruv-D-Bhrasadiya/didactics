"""Reusable, zone-aware Manim primitives for Didactics scenes."""
from __future__ import annotations

import textwrap
from typing import Iterable, Sequence

from manim import *
import manim_code_blocks as code_blocks

BACKGROUND = "#000000"
PANEL_SURFACE = "#111111"
DATA_STRUCTURE = "#FFFFFF"
CURRENT = "#FACC15"
CONFIRMED = "#22C55E"
REJECTED = "#EF4444"
MUTED = "#9CA3AF"

_ZONES = {
    "title_bar": ((0.0, 3.35), 13.4, 0.72),
    "left_canvas": ((-3.25, 0.25), 6.8, 4.85),
    "full_canvas": ((0.0, 0.25), 13.2, 4.85),
    "right_code_panel": ((3.55, 0.45), 6.1, 4.45),
    "state_tray": ((0.0, -2.55), 13.2, 0.62),
    "bottom_banner": ((0.0, -3.35), 13.4, 0.62),
}


def fit_in_zone(mobject: Mobject, zone: str = "left_canvas", pad: float = 0.14) -> Mobject:
    """Scale and position any mobject inside a named non-overlapping zone."""
    (cx, cy), max_w, max_h = _ZONES.get(zone, _ZONES["left_canvas"])
    tw, th = max(0.5, max_w - 2 * pad), max(0.4, max_h - 2 * pad)
    if getattr(mobject, "width", 0) > tw:
        mobject.scale_to_fit_width(tw)
    if getattr(mobject, "height", 0) > th:
        mobject.scale_to_fit_height(th)
    mobject.move_to([cx, cy, 0.0])
    return mobject


def safe_text(
    text: str,
    font_size: int = 22,
    color: str = DATA_STRUCTURE,
    max_width: float = 6.0,
    max_chars_per_line: int = 48,
) -> Text:
    lines: list[str] = []
    for paragraph in str(text or "").splitlines() or [""]:
        lines.extend(textwrap.wrap(paragraph, width=max_chars_per_line) or [""])
    mob = Text("\n".join(lines), font_size=font_size, color=color)
    if mob.width > max_width:
        mob.scale_to_fit_width(max_width)
    return mob


def make_code_block(source: str, language: str = "Python", max_width: float = 5.9, max_height: float = 4.25):
    aliases = {
        "python": ("Python",), "python3": ("Python",), "java": ("Java",), "c": ("C",),
        "c++": ("Cpp", "CPlusPlus", "Cplusplus"), "cpp": ("Cpp", "CPlusPlus", "Cplusplus"),
        "javascript": ("JavaScript", "Javascript"),
        "typescript": ("TypeScript",), "go": ("Go",), "rust": ("Rust",),
    }
    language_class = None
    for candidate in aliases.get(language.strip().lower(), ("Python",)):
        language_class = getattr(code_blocks, candidate, None)
        if language_class is not None:
            break
    if language_class is None:
        raise ValueError(f"Unsupported manim-code-blocks-redux language preset: {language}")
    block = code_blocks.CodeBlock(source, language=language_class)
    if block.width > max_width:
        block.scale_to_fit_width(max_width)
    if block.height > max_height:
        block.scale_to_fit_height(max_height)
    return block


def highlight_code_line(code_block: Mobject, line_numbers: Sequence[int], color: str = CURRENT, total_lines: int | None = None) -> VGroup:
    """Translucent highlight bar(s) over 1-based line numbers inside a code block."""
    highlights = VGroup()
    if not line_numbers:
        return highlights
    num_lines = total_lines or len(getattr(code_block, "lines", []) or []) or max(line_numbers)
    num_lines = max(1, int(num_lines))
    top_y = code_block.get_top()[1]
    line_h = code_block.height / num_lines
    for ln in line_numbers:
        if 1 <= ln <= num_lines:
            rect = Rectangle(
                width=code_block.width + 0.08,
                height=max(0.18, line_h * 0.92),
                stroke_color=color, stroke_width=1.4,
                fill_color=color, fill_opacity=0.16,
            )
            rect.move_to([code_block.get_center()[0], top_y - (ln - 0.5) * line_h, 0.0])
            highlights.add(rect)
    return highlights


def make_state_badge(text: str, state: str = "current", font_size: int = 20):
    colors = {"current": CURRENT, "confirmed": CONFIRMED, "rejected": REJECTED, "neutral": DATA_STRUCTURE}
    color = colors.get(state, CURRENT)
    label = Text(str(text), font_size=font_size, color=color)
    plate = RoundedRectangle(
        corner_radius=0.12, width=max(1.2, label.width + 0.36),
        height=label.height + 0.24, stroke_color=color,
        fill_color=BACKGROUND, fill_opacity=1,
    )
    label.move_to(plate.get_center())
    return VGroup(plate, label)


def make_title_bar(title: str, subtitle: str = "") -> VGroup:
    title_mob = Text(str(title), font_size=28, color=DATA_STRUCTURE, weight=BOLD)
    parts = VGroup(title_mob)
    if subtitle:
        sub = Text(str(subtitle), font_size=17, color=MUTED).next_to(title_mob, DOWN, buff=0.06)
        parts.add(sub)
    divider = Line(LEFT * 6.5, RIGHT * 6.5, color=MUTED, stroke_width=1.0, stroke_opacity=0.45)
    divider.next_to(parts, DOWN, buff=0.08)
    return fit_in_zone(VGroup(parts, divider), "title_bar", pad=0.04)


def make_bottom_banner(text: str, state: str = "neutral") -> VGroup:
    colors = {"current": CURRENT, "confirmed": CONFIRMED, "rejected": REJECTED, "neutral": DATA_STRUCTURE}
    color = colors.get(state, DATA_STRUCTURE)
    label = safe_text(text, font_size=19, color=color, max_width=12.4, max_chars_per_line=90)
    plate = RoundedRectangle(
        corner_radius=0.10,
        width=max(4.0, min(13.2, label.width + 0.5)),
        height=max(0.44, label.height + 0.2),
        stroke_color=color, stroke_width=1.3,
        fill_color=PANEL_SURFACE, fill_opacity=0.95,
    )
    label.move_to(plate.get_center())
    return fit_in_zone(VGroup(plate, label), "bottom_banner", pad=0.04)


def make_data_node(label: str, radius: float = 0.34):
    circle = Circle(radius=radius, color=DATA_STRUCTURE, stroke_width=2.0, fill_color=BACKGROUND, fill_opacity=1.0)
    text = Text(str(label), color=DATA_STRUCTURE, font_size=22).move_to(circle.get_center())
    if text.width > radius * 1.55:
        text.scale_to_fit_width(radius * 1.55)
    return VGroup(circle, text)


def make_pointer(label: str, color: str = CURRENT, direction: str = "down"):
    if direction == "up":
        arrow = Arrow(ORIGIN, UP * 0.52, color=color, buff=0)
        tag = Text(str(label), color=color, font_size=18).next_to(arrow, DOWN, buff=0.06)
    else:
        arrow = Arrow(ORIGIN, DOWN * 0.55, color=color, buff=0)
        tag = Text(str(label), color=color, font_size=18).next_to(arrow, UP, buff=0.06)
    return VGroup(arrow, tag)


def stack_pointers(target_mobject: Mobject, pointer_specs: Sequence[tuple[str, str]], direction: str = "above") -> VGroup:
    """Stack co-located pointers without label overlap."""
    group = VGroup()
    arrow_dir = "down" if direction == "above" else "up"
    edge = UP if direction == "above" else DOWN
    for idx, (label, color) in enumerate(pointer_specs):
        ptr = make_pointer(label, color=color, direction=arrow_dir)
        ptr.next_to(target_mobject, edge, buff=0.16 + idx * 0.42)
        group.add(ptr)
    return group


def make_array(values: Sequence, show_indices: bool = True, cell_size: float = 0.72, highlight_map: dict[int, str] | None = None) -> VGroup:
    """Indexed array VGroup exposing .cells, .labels, .indices."""
    hmap = highlight_map or {}
    cells, labels, indices = VGroup(), VGroup(), VGroup()
    for idx, val in enumerate(values):
        color = hmap.get(idx, DATA_STRUCTURE)
        box = Square(side_length=cell_size, stroke_color=color, stroke_width=2.0, fill_color=BACKGROUND, fill_opacity=1.0)
        box.move_to(RIGHT * idx * cell_size)
        lbl = Text(str(val), font_size=22, color=color).move_to(box.get_center())
        if lbl.width > cell_size * 0.76:
            lbl.scale_to_fit_width(cell_size * 0.76)
        cells.add(box)
        labels.add(lbl)
        if show_indices:
            indices.add(Text(str(idx), font_size=15, color=MUTED).next_to(box, DOWN, buff=0.08))
    group = VGroup(cells, labels, indices) if show_indices else VGroup(cells, labels)
    group.move_to(ORIGIN)
    group.cells = cells  # type: ignore[attr-defined]
    group.labels = labels  # type: ignore[attr-defined]
    group.indices = indices  # type: ignore[attr-defined]
    return group


def make_linked_list(values: Sequence, cycle_to: int | None = None, node_radius: float = 0.34, spacing: float = 1.35) -> VGroup:
    """Linked list with optional cycle back-edge, exposing .nodes and .arrows."""
    nodes, arrows = VGroup(), VGroup()
    for idx, val in enumerate(values):
        n = make_data_node(str(val), radius=node_radius)
        n.move_to(RIGHT * idx * spacing)
        nodes.add(n)
    for idx in range(len(nodes) - 1):
        arrows.add(Arrow(nodes[idx].get_right(), nodes[idx + 1].get_left(), buff=0.06, color=DATA_STRUCTURE, stroke_width=2.2))
    group = VGroup(nodes, arrows)
    if cycle_to is not None and 0 <= cycle_to < len(nodes):
        back = CurvedArrow(nodes[-1].get_bottom() + DOWN * 0.05, nodes[cycle_to].get_bottom() + DOWN * 0.05, angle=-TAU / 5, color=CURRENT, stroke_width=2.2)
        arrows.add(back)
        group.add(back)
    elif len(nodes) > 0:
        null_lbl = Text("null", font_size=18, color=MUTED).next_to(nodes[-1], RIGHT, buff=0.55)
        group.add(Arrow(nodes[-1].get_right(), null_lbl.get_left(), buff=0.06, color=MUTED, stroke_width=1.8), null_lbl)
    group.move_to(ORIGIN)
    group.nodes = nodes  # type: ignore[attr-defined]
    group.arrows = arrows  # type: ignore[attr-defined]
    return group


def make_hash_map(entries: Iterable[tuple], title: str = "Hash Map", max_rows: int = 6) -> VGroup:
    rows_list = list(entries)[:max_rows]
    rows = VGroup(VGroup(Text("key", font_size=16, color=MUTED), Text("val", font_size=16, color=MUTED)).arrange(RIGHT, buff=0.8))
    for k, v in rows_list:
        rows.add(VGroup(
            Text(str(k), font_size=19, color=CURRENT),
            Text(":", font_size=18, color=MUTED),
            Text(str(v), font_size=19, color=DATA_STRUCTURE),
        ).arrange(RIGHT, buff=0.18))
    if not rows_list:
        rows.add(Text("(empty)", font_size=16, color=MUTED))
    rows.arrange(DOWN, buff=0.14, aligned_edge=LEFT)
    header = Text(title, font_size=17, color=MUTED).next_to(rows, UP, buff=0.14, aligned_edge=LEFT)
    inner = VGroup(header, rows)
    plate = RoundedRectangle(
        corner_radius=0.14, width=inner.width + 0.4, height=inner.height + 0.36,
        stroke_color=DATA_STRUCTURE, stroke_width=1.4, fill_color=PANEL_SURFACE, fill_opacity=0.92,
    )
    inner.move_to(plate.get_center())
    return VGroup(plate, inner)


def sync_wait_until(scene: Scene, elapsed_so_far: float, target_timestamp: float, min_wait: float = 0.05) -> float:
    delta = float(target_timestamp) - float(elapsed_so_far)
    if delta > min_wait:
        scene.wait(delta)
        return float(target_timestamp)
    return float(elapsed_so_far)
