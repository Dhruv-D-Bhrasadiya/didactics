"""Pure-Python catalog of Didactics' fixed visual contract, zones, and Manim components.

Safe to import without Manim installed so Visual Director, Scene Builder,
and unit tests can reference exact component names and layout bounds.
"""
from __future__ import annotations

PALETTE = {
    "background": "#000000",
    "panel_surface": "#111111",
    "data_structure": "#FFFFFF",
    "current": "#FACC15",
    "confirmed": "#22C55E",
    "rejected": "#EF4444",
    "muted": "#9CA3AF",
    "code_theme": "One Dark Pro",
}

# Screen coordinate bounds for default 16:9 Manim frame (14.22 x 8.0 units)
# leaving >= 0.25 unit safe margin on every edge.
ZONES = {
    "title_bar": {
        "center": (0.0, 3.35),
        "max_width": 13.4,
        "max_height": 0.72,
        "description": "Top title bar with scene title and optional step pill.",
    },
    "left_canvas": {
        "center": (-3.25, 0.25),
        "max_width": 6.8,
        "max_height": 4.9,
        "description": "Primary algorithm data-structure visualization area.",
    },
    "full_canvas": {
        "center": (0.0, 0.25),
        "max_width": 13.2,
        "max_height": 4.9,
        "description": "Full-width visualization area when no code panel is shown.",
    },
    "right_code_panel": {
        "center": (3.55, 0.45),
        "max_width": 6.1,
        "max_height": 4.5,
        "description": "Syntax-highlighted One Dark Pro code block panel.",
    },
    "state_tray": {
        "center": (0.0, -2.55),
        "max_width": 13.2,
        "max_height": 0.65,
        "description": "Compact live state readout badges (yellow/green/red).",
    },
    "bottom_banner": {
        "center": (0.0, -3.35),
        "max_width": 13.4,
        "max_height": 0.65,
        "description": "Concise single-line insight or complexity takeaway.",
    },
}

COMPONENT_CATALOG: dict[str, str] = {
    "fit_in_zone": "fit_in_zone(mobject, zone='left_canvas', pad=0.15) -> Scales and centers any mobject inside a named non-overlapping screen zone.",
    "safe_text": "safe_text(text, font_size=24, color=DATA_STRUCTURE, max_width=6.0, max_chars_per_line=48) -> Wrapped text guaranteed not to clip.",
    "make_title_bar": "make_title_bar(title, subtitle='', scene_badge='') -> Top title bar fitted cleanly inside title_bar zone.",
    "make_bottom_banner": "make_bottom_banner(text, state='neutral') -> Concise takeaway banner inside bottom_banner zone.",
    "make_state_tray": "make_state_tray(items) -> Row of (label, state) badges inside state_tray zone; state in current|confirmed|rejected|neutral.",
    "make_code_block": "make_code_block(source, language='Python', max_width=5.8, max_height=4.3) -> One Dark Pro syntax-highlighted code block via manim-code-blocks-redux.",
    "highlight_code_line": "highlight_code_line(code_block, line_numbers, color=CURRENT) -> Returns subtle highlight rectangle(s) over 1-based line numbers.",
    "make_state_badge": "make_state_badge(text, state='current', font_size=20) -> Rounded status badge pill.",
    "make_data_node": "make_data_node(label, radius=0.34, stroke_color=DATA_STRUCTURE) -> Circular node with centered label.",
    "make_pointer": "make_pointer(label, color=CURRENT, direction='down') -> Directional labeled pointer arrow.",
    "stack_pointers": "stack_pointers(target_mobject, pointer_specs, direction='above', base_buff=0.18, step_buff=0.45) -> Stacks co-located pointers without overlap.",
    "make_array": "make_array(values, show_indices=True, cell_size=0.72, highlight_map=None) -> Indexed array VGroup with .cells, .labels, .indices attributes.",
    "highlight_array_cell": "highlight_array_cell(array_group, index, color=CURRENT) -> Recolors one cell stroke/text safely.",
    "make_linked_list": "make_linked_list(values, cycle_to=None, node_radius=0.34, spacing=1.35) -> Linked list with arrows, optional cycle back-edge, and .nodes/.arrows.",
    "make_stack": "make_stack(items, max_visible=6, cell_width=1.4, cell_height=0.52) -> Vertical LIFO stack container with top label.",
    "make_queue": "make_queue(items, max_visible=7, cell_size=0.68) -> Horizontal FIFO queue with front/rear labels.",
    "make_hash_map": "make_hash_map(entries, title='Hash Map', max_rows=6) -> Key-value two-column table panel.",
    "make_hash_set": "make_hash_set(items, title='Seen Set') -> Compact rounded container of unique pills.",
    "make_matrix": "make_matrix(grid, cell_size=0.62, highlight_cells=None) -> 2D matrix/DP grid with row/col indices and .cells dict.",
    "make_tree": "make_tree(values, node_radius=0.3, level_height=1.05, width_span=5.2) -> Binary tree rendered from LeetCode level-order array (None for gaps).",
    "make_graph": "make_graph(nodes, edges, directed=False, node_radius=0.3) -> Circular/force-safe graph layout with non-overlapping edge lines.",
    "make_complexity_card": "make_complexity_card(approach_name, time_complexity, space_complexity, highlight=False) -> Compact Big-O summary card.",
    "make_comparison_table": "make_comparison_table(rows, headers=('Approach', 'Time', 'Space')) -> Clean comparison grid for brute force vs optimal.",
    "make_panel_box": "make_panel_box(content, title='', stroke_color=DATA_STRUCTURE, padding=0.22) -> Subtle near-black framed container.",
    "sync_wait_until": "sync_wait_until(scene, elapsed_so_far, target_timestamp, min_wait=0.05) -> Safely waits until target audio timestamp without negative waits.",
}


def format_catalog_for_prompt() -> str:
    """Compact bullet list injected into Visual Director and Scene Builder prompts."""
    lines = ["AVAILABLE REUSABLE MANIM COMPONENTS (import from backend.services.manim_components):"]
    for name, doc in COMPONENT_CATALOG.items():
        lines.append(f"- {name}: {doc}")
    lines.append("\nNAMED SCREEN ZONES (keep >= 0.25 unit margin, zero overlap):")
    for zone_name, meta in ZONES.items():
        cx, cy = meta["center"]
        lines.append(
            f"- {zone_name}: center=({cx}, {cy}), max={meta['max_width']}x{meta['max_height']} — {meta['description']}"
        )
    return "\n".join(lines)


def get_component_names() -> tuple[str, ...]:
    return tuple(COMPONENT_CATALOG.keys())
