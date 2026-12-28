"""Reusable, zone-aware Manim primitives for Didactics scenes.

Every component obeys the fixed visual contract:
- Pitch-black background: #000000
- White data structures & neutral labels: #FFFFFF
- One Dark Pro code syntax via manim-code-blocks-redux
- Yellow #FACC15 = current, Green #22C55E = confirmed, Red #EF4444 = rejected
"""
from __future__ import annotations

import math
import textwrap
from typing import Iterable, Sequence

from manim import *
import manim_code_blocks as code_blocks

from backend.services.manim_catalog import PALETTE, ZONES

BACKGROUND = PALETTE["background"]
PANEL_SURFACE = PALETTE["panel_surface"]
DATA_STRUCTURE = PALETTE["data_structure"]
CURRENT = PALETTE["current"]
CONFIRMED = PALETTE["confirmed"]
REJECTED = PALETTE["rejected"]
MUTED = PALETTE["muted"]

_STATE_COLORS = {
    "current": CURRENT,
    "confirmed": CONFIRMED,
    "rejected": REJECTED,
    "neutral": DATA_STRUCTURE,
    "muted": MUTED,
}


# ---------------------------------------------------------------------------
# Zone layout & text safety helpers
# ---------------------------------------------------------------------------

def fit_in_zone(mobject: Mobject, zone: str = "left_canvas", pad: float = 0.15) -> Mobject:
    """Scale and position any mobject so it never overflows its reserved zone."""
    spec = ZONES.get(zone, ZONES["left_canvas"])
    max_w = max(0.5, float(spec["max_width"]) - 2 * pad)
    max_h = max(0.4, float(spec["max_height"]) - 2 * pad)
    if getattr(mobject, "width", 0) > max_w:
        mobject.scale_to_fit_width(max_w)
    if getattr(mobject, "height", 0) > max_h:
        mobject.scale_to_fit_height(max_h)
    cx, cy = spec["center"]
    mobject.move_to([cx, cy, 0.0])
    return mobject


def safe_text(
    text: str,
    font_size: int = 24,
    color: str = DATA_STRUCTURE,
    max_width: float = 6.0,
    max_chars_per_line: int = 48,
) -> Text:
    """Render wrapped text guaranteed to stay within max_width."""
    raw = str(text or "")
    lines: list[str] = []
    for paragraph in raw.splitlines() or [""]:
        wrapped = textwrap.wrap(paragraph, width=max_chars_per_line) or [""]
        lines.extend(wrapped)
    mob = Text("\n".join(lines), font_size=font_size, color=color)
    if mob.width > max_width:
        mob.scale_to_fit_width(max_width)
    return mob


def make_panel_box(
    content: Mobject,
    title: str = "",
    stroke_color: str = DATA_STRUCTURE,
    padding: float = 0.22,
) -> VGroup:
    """Frame content inside a subtle near-black panel."""
    group = VGroup()
    inner = VGroup(content)
    if title:
        header = Text(title, font_size=18, color=MUTED)
        header.next_to(content, UP, buff=0.14, aligned_edge=LEFT)
        inner = VGroup(header, content)
    plate = RoundedRectangle(
        corner_radius=0.14,
        width=inner.width + 2 * padding,
        height=inner.height + 2 * padding,
        stroke_color=stroke_color,
        stroke_width=1.4,
        fill_color=PANEL_SURFACE,
        fill_opacity=0.92,
    )
    inner.move_to(plate.get_center())
    group.add(plate, inner)
    return group


def make_title_bar(title: str, subtitle: str = "", scene_badge: str = "") -> VGroup:
    """Create a non-overlapping top title bar aligned to title_bar zone."""
    items = VGroup()
    title_mob = Text(str(title), font_size=30, color=DATA_STRUCTURE, weight=BOLD)
    items.add(title_mob)
    if subtitle:
        sub_mob = Text(str(subtitle), font_size=18, color=MUTED)
        sub_mob.next_to(title_mob, DOWN, buff=0.06)
        items.add(sub_mob)
    if scene_badge:
        badge = make_state_badge(scene_badge, state="current", font_size=16)
        badge.next_to(title_mob, LEFT, buff=0.25)
        items.add(badge)
    divider = Line(LEFT * 6.5, RIGHT * 6.5, color=MUTED, stroke_width=1.0, stroke_opacity=0.45)
    divider.next_to(items, DOWN, buff=0.10)
    bar = VGroup(items, divider)
    return fit_in_zone(bar, "title_bar", pad=0.04)


def make_bottom_banner(text: str, state: str = "neutral") -> VGroup:
    """Single-line takeaway or complexity statement pinned to bottom_banner zone."""
    color = _STATE_COLORS.get(state, DATA_STRUCTURE)
    label = safe_text(text, font_size=20, color=color, max_width=12.6, max_chars_per_line=92)
    plate = RoundedRectangle(
        corner_radius=0.10,
        width=max(4.0, min(13.2, label.width + 0.55)),
        height=max(0.46, label.height + 0.22),
        stroke_color=color,
        stroke_width=1.4,
        fill_color=PANEL_SURFACE,
        fill_opacity=0.95,
    )
    label.move_to(plate.get_center())
    return fit_in_zone(VGroup(plate, label), "bottom_banner", pad=0.04)


def make_state_tray(items: Sequence[tuple[str, str]]) -> VGroup:
    """Compact horizontal row of (label, state) badges inside state_tray zone."""
    badges = VGroup(*[
        make_state_badge(str(text), state=st, font_size=18)
        for text, st in items
    ])
    if len(badges) > 0:
        badges.arrange(RIGHT, buff=0.25)
    return fit_in_zone(badges, "state_tray", pad=0.04)


# ---------------------------------------------------------------------------
# Code block helpers (manim-code-blocks-redux, One Dark Pro)
# ---------------------------------------------------------------------------

def make_code_block(
    source: str,
    language: str = "Python",
    max_width: float = 5.8,
    max_height: float = 4.3,
):
    aliases = {
        "python": ("Python",),
        "python3": ("Python",),
        "java": ("Java",),
        "c": ("C",),
        "c++": ("Cpp", "CPlusPlus", "Cplusplus"),
        "cpp": ("Cpp", "CPlusPlus", "Cplusplus"),
        "javascript": ("JavaScript", "Javascript"),
        "typescript": ("TypeScript",),
        "go": ("Go",),
        "rust": ("Rust",),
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


def highlight_code_line(
    code_block: Mobject,
    line_numbers: Sequence[int],
    color: str = CURRENT,
    total_lines: int | None = None,
) -> VGroup:
    """Create translucent highlight bar(s) over 1-based line numbers in a code block."""
    highlights = VGroup()
    if not line_numbers:
        return highlights
    num_lines = total_lines
    if num_lines is None:
        lines_attr = getattr(code_block, "lines", None)
        if lines_attr is not None:
            num_lines = len(lines_attr)
        else:
            num_lines = max(line_numbers)
    num_lines = max(1, int(num_lines))
    top_y = code_block.get_top()[1]
    line_h = code_block.height / num_lines
    for ln in line_numbers:
        if ln < 1 or ln > num_lines:
            continue
        rect = Rectangle(
            width=code_block.width + 0.08,
            height=max(0.18, line_h * 0.92),
            stroke_color=color,
            stroke_width=1.4,
            fill_color=color,
            fill_opacity=0.16,
        )
        y = top_y - (ln - 0.5) * line_h
        rect.move_to([code_block.get_center()[0], y, 0.0])
        highlights.add(rect)
    return highlights


# ---------------------------------------------------------------------------
# Basic primitives & pointers
# ---------------------------------------------------------------------------

def make_state_badge(text: str, state: str = "current", font_size: int = 20) -> VGroup:
    color = _STATE_COLORS.get(state, CURRENT)
    label = Text(str(text), font_size=font_size, color=color)
    plate = RoundedRectangle(
        corner_radius=0.12,
        width=max(1.1, label.width + 0.36),
        height=label.height + 0.22,
        stroke_color=color,
        stroke_width=1.8,
        fill_color=BACKGROUND,
        fill_opacity=1.0,
    )
    label.move_to(plate.get_center())
    return VGroup(plate, label)


def make_data_node(label: str, radius: float = 0.34, stroke_color: str = DATA_STRUCTURE) -> VGroup:
    circle = Circle(radius=radius, color=stroke_color, stroke_width=2.0, fill_color=BACKGROUND, fill_opacity=1.0)
    text = Text(str(label), color=DATA_STRUCTURE, font_size=22).move_to(circle.get_center())
    if text.width > radius * 1.55:
        text.scale_to_fit_width(radius * 1.55)
    return VGroup(circle, text)


def make_pointer(label: str, color: str = CURRENT, direction: str = "down") -> VGroup:
    if direction == "up":
        arrow = Arrow(ORIGIN, UP * 0.52, color=color, buff=0, stroke_width=3.0)
        tag = Text(str(label), color=color, font_size=18).next_to(arrow, DOWN, buff=0.06)
    elif direction == "left":
        arrow = Arrow(ORIGIN, LEFT * 0.52, color=color, buff=0, stroke_width=3.0)
        tag = Text(str(label), color=color, font_size=18).next_to(arrow, RIGHT, buff=0.06)
    elif direction == "right":
        arrow = Arrow(ORIGIN, RIGHT * 0.52, color=color, buff=0, stroke_width=3.0)
        tag = Text(str(label), color=color, font_size=18).next_to(arrow, LEFT, buff=0.06)
    else:
        arrow = Arrow(ORIGIN, DOWN * 0.52, color=color, buff=0, stroke_width=3.0)
        tag = Text(str(label), color=color, font_size=18).next_to(arrow, UP, buff=0.06)
    return VGroup(arrow, tag)


def stack_pointers(
    target_mobject: Mobject,
    pointer_specs: Sequence[tuple[str, str]],
    direction: str = "above",
    base_buff: float = 0.16,
    step_buff: float = 0.42,
) -> VGroup:
    """Stack multiple co-located pointers cleanly so labels never overlap."""
    group = VGroup()
    arrow_dir = "down" if direction == "above" else "up"
    edge_dir = UP if direction == "above" else DOWN
    for idx, (label, color) in enumerate(pointer_specs):
        ptr = make_pointer(label, color=color, direction=arrow_dir)
        ptr.next_to(target_mobject, edge_dir, buff=base_buff + idx * step_buff)
        group.add(ptr)
    return group


# ---------------------------------------------------------------------------
# Algorithm data structures
# ---------------------------------------------------------------------------

def make_array(
    values: Sequence,
    show_indices: bool = True,
    cell_size: float = 0.72,
    highlight_map: dict[int, str] | None = None,
) -> VGroup:
    """Indexed array VGroup exposing .cells, .labels, .indices."""
    hmap = highlight_map or {}
    group = VGroup()
    cells = VGroup()
    labels = VGroup()
    indices = VGroup()
    for idx, val in enumerate(values):
        color = hmap.get(idx, DATA_STRUCTURE)
        box = Square(side_length=cell_size, stroke_color=color, stroke_width=2.0, fill_color=BACKGROUND, fill_opacity=1.0)
        lbl = Text(str(val), font_size=22, color=color)
        if lbl.width > cell_size * 0.76:
            lbl.scale_to_fit_width(cell_size * 0.76)
        box.move_to(RIGHT * idx * cell_size)
        lbl.move_to(box.get_center())
        cells.add(box)
        labels.add(lbl)
        if show_indices:
            idx_mob = Text(str(idx), font_size=15, color=MUTED).next_to(box, DOWN, buff=0.08)
            indices.add(idx_mob)
    group.add(cells, labels)
    if show_indices:
        group.add(indices)
    group.move_to(ORIGIN)
    group.cells = cells  # type: ignore[attr-defined]
    group.labels = labels  # type: ignore[attr-defined]
    group.indices = indices  # type: ignore[attr-defined]
    return group


def highlight_array_cell(array_group: VGroup, index: int, color: str = CURRENT) -> None:
    """Recolor a single cell border and value label in place."""
    if 0 <= index < len(array_group.cells):  # type: ignore[attr-defined]
        array_group.cells[index].set_stroke(color=color)  # type: ignore[attr-defined]
        array_group.labels[index].set_color(color)  # type: ignore[attr-defined]


def make_linked_list(
    values: Sequence,
    cycle_to: int | None = None,
    node_radius: float = 0.34,
    spacing: float = 1.35,
) -> VGroup:
    """Linked list with optional cycle back-edge, exposing .nodes and .arrows."""
    group = VGroup()
    nodes = VGroup()
    arrows = VGroup()
    for idx, val in enumerate(values):
        node = make_data_node(str(val), radius=node_radius)
        node.move_to(RIGHT * idx * spacing)
        nodes.add(node)
    for idx in range(len(nodes) - 1):
        arr = Arrow(
            nodes[idx].get_right(),
            nodes[idx + 1].get_left(),
            buff=0.06,
            color=DATA_STRUCTURE,
            stroke_width=2.2,
            max_tip_length_to_length_ratio=0.22,
        )
        arrows.add(arr)
    group.add(nodes, arrows)
    if cycle_to is not None and 0 <= cycle_to < len(nodes) and len(nodes) > 0:
        back = CurvedArrow(
            nodes[-1].get_bottom() + DOWN * 0.05,
            nodes[cycle_to].get_bottom() + DOWN * 0.05,
            angle=-TAU / 5,
            color=CURRENT,
            stroke_width=2.2,
        )
        arrows.add(back)
        group.add(back)
    elif len(nodes) > 0:
        null_lbl = Text("null", font_size=18, color=MUTED).next_to(nodes[-1], RIGHT, buff=0.55)
        null_arr = Arrow(nodes[-1].get_right(), null_lbl.get_left(), buff=0.06, color=MUTED, stroke_width=1.8)
        group.add(null_arr, null_lbl)
    group.move_to(ORIGIN)
    group.nodes = nodes  # type: ignore[attr-defined]
    group.arrows = arrows  # type: ignore[attr-defined]
    return group


def make_stack(
    items: Sequence,
    max_visible: int = 6,
    cell_width: float = 1.4,
    cell_height: float = 0.52,
) -> VGroup:
    """Vertical LIFO stack with TOP marker."""
    shown = list(items)[-max_visible:]
    boxes = VGroup()
    for idx, val in enumerate(shown):
        color = CURRENT if idx == len(shown) - 1 else DATA_STRUCTURE
        rect = Rectangle(width=cell_width, height=cell_height, stroke_color=color, stroke_width=2.0)
        lbl = Text(str(val), font_size=20, color=color).move_to(rect.get_center())
        if lbl.width > cell_width * 0.8:
            lbl.scale_to_fit_width(cell_width * 0.8)
        cell = VGroup(rect, lbl)
        cell.move_to(UP * idx * cell_height)
        boxes.add(cell)
    title = Text("STACK (LIFO)", font_size=16, color=MUTED)
    if len(boxes) > 0:
        title.next_to(boxes, DOWN, buff=0.16)
        top_lbl = Text("top", font_size=15, color=CURRENT).next_to(boxes[-1], RIGHT, buff=0.16)
        group = VGroup(boxes, title, top_lbl)
    else:
        empty = Text("empty", font_size=18, color=MUTED)
        title.next_to(empty, DOWN, buff=0.14)
        group = VGroup(empty, title)
    group.move_to(ORIGIN)
    return group


def make_queue(items: Sequence, max_visible: int = 7, cell_size: float = 0.68) -> VGroup:
    """Horizontal FIFO queue with front/rear markers."""
    shown = list(items)[:max_visible]
    arr = make_array(shown or ["empty"], show_indices=False, cell_size=cell_size)
    label = Text("QUEUE (FIFO)", font_size=16, color=MUTED).next_to(arr, UP, buff=0.14)
    group = VGroup(label, arr)
    if shown:
        front = Text("front", font_size=15, color=CONFIRMED).next_to(arr.cells[0], DOWN, buff=0.12)  # type: ignore[attr-defined]
        rear = Text("rear", font_size=15, color=CURRENT).next_to(arr.cells[-1], DOWN, buff=0.12)  # type: ignore[attr-defined]
        group.add(front, rear)
    group.move_to(ORIGIN)
    return group


def make_hash_map(entries: Iterable[tuple], title: str = "Hash Map", max_rows: int = 6) -> VGroup:
    """Compact two-column key -> value table."""
    rows_list = list(entries)[:max_rows]
    table_rows = VGroup()
    header = VGroup(
        Text("key", font_size=16, color=MUTED),
        Text("value", font_size=16, color=MUTED),
    )
    header.arrange(RIGHT, buff=0.8)
    table_rows.add(header)
    for k, v in rows_list:
        row = VGroup(
            Text(str(k), font_size=19, color=CURRENT),
            Text("->", font_size=18, color=MUTED),
            Text(str(v), font_size=19, color=DATA_STRUCTURE),
        )
        row.arrange(RIGHT, buff=0.22)
        table_rows.add(row)
    if not rows_list:
        table_rows.add(Text("(empty)", font_size=17, color=MUTED))
    table_rows.arrange(DOWN, buff=0.14, aligned_edge=LEFT)
    return make_panel_box(table_rows, title=title, stroke_color=DATA_STRUCTURE, padding=0.2)


def make_hash_set(items: Sequence, title: str = "Seen Set") -> VGroup:
    pills = VGroup(*[make_state_badge(str(x), state="confirmed", font_size=18) for x in items])
    if len(pills) == 0:
        pills = VGroup(Text("{ empty }", font_size=18, color=MUTED))
    else:
        pills.arrange(RIGHT, buff=0.14)
    return make_panel_box(pills, title=title, stroke_color=CONFIRMED, padding=0.18)


def make_matrix(
    grid: Sequence[Sequence],
    cell_size: float = 0.62,
    highlight_cells: dict[tuple[int, int], str] | None = None,
) -> VGroup:
    """2D matrix/DP grid exposing .cells[(r, c)]."""
    hmap = highlight_cells or {}
    group = VGroup()
    cell_map: dict[tuple[int, int], VGroup] = {}
    for r, row in enumerate(grid):
        for c, val in enumerate(row):
            color = hmap.get((r, c), DATA_STRUCTURE)
            sq = Square(side_length=cell_size, stroke_color=color, stroke_width=1.8, fill_color=BACKGROUND, fill_opacity=1.0)
            sq.move_to(RIGHT * c * cell_size + DOWN * r * cell_size)
            txt = Text(str(val), font_size=20, color=color).move_to(sq.get_center())
            if txt.width > cell_size * 0.76:
                txt.scale_to_fit_width(cell_size * 0.76)
            cell = VGroup(sq, txt)
            cell_map[(r, c)] = cell
            group.add(cell)
    group.move_to(ORIGIN)
    group.cells = cell_map  # type: ignore[attr-defined]
    return group


def make_tree(
    values: Sequence,
    node_radius: float = 0.30,
    level_height: float = 1.05,
    width_span: float = 5.2,
) -> VGroup:
    """Binary tree from LeetCode level-order list (None denotes absent nodes)."""
    group = VGroup()
    if not values or values[0] is None:
        return group
    nodes_by_idx: dict[int, VGroup] = {}
    edges = VGroup()
    positions: dict[int, np.ndarray] = {}

    def _place(idx: int, x: float, y: float, span: float) -> None:
        if idx >= len(values) or values[idx] is None:
            return
        pos = np.array([x, y, 0.0])
        positions[idx] = pos
        node = make_data_node(str(values[idx]), radius=node_radius)
        node.move_to(pos)
        nodes_by_idx[idx] = node
        left_idx = 2 * idx + 1
        right_idx = 2 * idx + 2
        _place(left_idx, x - span / 2, y - level_height, span / 2)
        _place(right_idx, x + span / 2, y - level_height, span / 2)
        if left_idx in positions:
            edges.add(Line(pos, positions[left_idx], color=DATA_STRUCTURE, stroke_width=1.8).set_z_index(-1))
        if right_idx in positions:
            edges.add(Line(pos, positions[right_idx], color=DATA_STRUCTURE, stroke_width=1.8).set_z_index(-1))

    _place(0, 0.0, 0.0, width_span / 2)
    group.add(edges, *nodes_by_idx.values())
    group.move_to(ORIGIN)
    group.nodes_by_idx = nodes_by_idx  # type: ignore[attr-defined]
    return group


def make_graph(
    nodes: Sequence,
    edges: Sequence[tuple],
    directed: bool = False,
    node_radius: float = 0.30,
    layout_radius: float = 1.75,
) -> VGroup:
    """Circular-layout graph avoiding node overlaps."""
    group = VGroup()
    node_map: dict = {}
    n = max(1, len(nodes))
    for i, label in enumerate(nodes):
        angle = TAU * i / n + PI / 2
        pos = np.array([math.cos(angle) * layout_radius, math.sin(angle) * layout_radius, 0.0])
        mob = make_data_node(str(label), radius=node_radius)
        mob.move_to(pos)
        node_map[label] = mob
    edge_group = VGroup()
    for u, v in edges:
        if u not in node_map or v not in node_map:
            continue
        p1, p2 = node_map[u].get_center(), node_map[v].get_center()
        if directed:
            edge_group.add(Arrow(p1, p2, buff=node_radius + 0.04, color=DATA_STRUCTURE, stroke_width=1.8))
        else:
            edge_group.add(Line(p1, p2, color=DATA_STRUCTURE, stroke_width=1.8))
    group.add(edge_group, *node_map.values())
    group.move_to(ORIGIN)
    group.node_map = node_map  # type: ignore[attr-defined]
    return group


def make_complexity_card(
    approach_name: str,
    time_complexity: str,
    space_complexity: str,
    highlight: bool = False,
) -> VGroup:
    accent = CONFIRMED if highlight else DATA_STRUCTURE
    body = VGroup(
        Text(f"Time:  {time_complexity}", font_size=20, color=CURRENT if not highlight else CONFIRMED),
        Text(f"Space: {space_complexity}", font_size=20, color=DATA_STRUCTURE),
    )
    body.arrange(DOWN, buff=0.14, aligned_edge=LEFT)
    return make_panel_box(body, title=approach_name, stroke_color=accent, padding=0.22)


def make_comparison_table(
    rows: Sequence[Sequence[str]],
    headers: Sequence[str] = ("Approach", "Time", "Space"),
) -> VGroup:
    table_lines = VGroup()
    hdr = VGroup(*[Text(str(h), font_size=18, color=MUTED, weight=BOLD) for h in headers])
    hdr.arrange(RIGHT, buff=0.85)
    table_lines.add(hdr)
    for r_idx, row in enumerate(rows):
        color = CONFIRMED if r_idx == len(rows) - 1 else DATA_STRUCTURE
        line = VGroup(*[Text(str(cell), font_size=19, color=color) for cell in row])
        line.arrange(RIGHT, buff=0.85)
        table_lines.add(line)
    table_lines.arrange(DOWN, buff=0.18, aligned_edge=LEFT)
    return make_panel_box(table_lines, title="Complexity Comparison", stroke_color=DATA_STRUCTURE, padding=0.24)


def sync_wait_until(scene: Scene, elapsed_so_far: float, target_timestamp: float, min_wait: float = 0.05) -> float:
    """Wait smoothly until target audio timestamp; returns updated elapsed time."""
    delta = float(target_timestamp) - float(elapsed_so_far)
    if delta > min_wait:
        scene.wait(delta)
        return float(target_timestamp)
    return float(elapsed_so_far)
