from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any

from .core import Store, ZwickyError, latest_cca, pair_key, pareto_frontier


COLORS = {
    "incompatible": "#ef5350",
    "tension": "#ffb300",
    "ok": "#80cbc4",
    "unassessed": "#f7f8f3",
    "masked": "#c9c9c9",
    "header": "#bdbdbd",
    "grid": "#707070",
}
SYMBOLS = {"incompatible": "×", "tension": "!", "ok": "✓", "unassessed": ""}


def _rect(x: float, y: float, width: float, height: float, fill: str, title: str = "") -> str:
    tooltip = f"<title>{escape(title)}</title>" if title else ""
    return (
        f'<g>{tooltip}<rect x="{x}" y="{y}" width="{width}" height="{height}" '
        f'fill="{fill}" stroke="{COLORS["grid"]}" stroke-width="1"/></g>'
    )


def _text(
    x: float,
    y: float,
    value: str,
    *,
    anchor: str = "start",
    size: int = 13,
    weight: str = "normal",
    transform: str = "",
) -> str:
    transform_attr = f' transform="{transform}"' if transform else ""
    return (
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" dominant-baseline="middle" '
        f'font-family="Arial, Helvetica, sans-serif" font-size="{size}" font-weight="{weight}"'
        f'{transform_attr}>{escape(value)}</text>'
    )


def _svg_document(
    dimensions: list[dict[str, Any]],
    judgments: dict[str, dict[str, Any]],
    mode: str,
    cell_size: float,
) -> tuple[str, dict[str, int], list[dict[str, Any]], int, int]:
    cell = max(24, round(cell_size * 100))
    dimension_width = 150
    value_width = 210
    matrix_x = 24 + dimension_width + value_width
    title_height = 56
    group_header_height = 42
    value_header_height = 170
    matrix_y = title_height + group_header_height + value_header_height

    column_values = [value for dim in dimensions[:-1] for value in dim["values"]]
    row_values = [value for dim in dimensions[1:] for value in dim["values"]]
    dim_order = {dim["id"]: index for index, dim in enumerate(dimensions)}
    width = matrix_x + len(column_values) * cell + 24
    height = matrix_y + len(row_values) * cell + 72
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _text(24, 30, "Cross-consistency assessment", size=22, weight="bold"),
    ]

    # Column dimension headers and vertically set value labels occupy their own
    # fixed regions, so they can never collide with the title or legend.
    column_offset = 0
    for dim in dimensions[:-1]:
        span = len(dim["values"]) * cell
        x = matrix_x + column_offset * cell
        parts.append(_rect(x, title_height, span, group_header_height, COLORS["header"]))
        parts.append(_text(x + span / 2, title_height + group_header_height / 2, dim["name"], anchor="middle", size=14, weight="bold"))
        for local_index, value in enumerate(dim["values"]):
            value_x = x + local_index * cell
            parts.append(_rect(value_x, title_height + group_header_height, cell, value_header_height, "#ffffff"))
            text_x = value_x + cell / 2
            text_y = matrix_y - 10
            parts.append(_text(text_x, text_y, value["name"], size=12, transform=f"rotate(-90 {text_x} {text_y})"))
        column_offset += len(dim["values"])

    plotted: list[dict[str, Any]] = []
    counts = {"incompatible": 0, "tension": 0, "ok": 0, "unassessed": 0}
    row_offset = 0
    for dim in dimensions[1:]:
        span = len(dim["values"]) * cell
        group_y = matrix_y + row_offset * cell
        parts.append(_rect(24, group_y, dimension_width, span, COLORS["header"]))
        parts.append(_text(34, group_y + 22, dim["name"], size=14, weight="bold"))
        for local_index, row_value in enumerate(dim["values"]):
            row_index = row_offset + local_index
            y = matrix_y + row_index * cell
            parts.append(_rect(24 + dimension_width, y, value_width, cell, "#ffffff"))
            parts.append(_text(24 + dimension_width + 10, y + cell / 2, row_value["name"], size=13))

            for column_index, column_value in enumerate(column_values):
                x = matrix_x + column_index * cell
                valid = dim_order[column_value["dim_id"]] < dim_order[row_value["dim_id"]]
                if valid:
                    judgment = judgments.get(pair_key(row_value["id"], column_value["id"]))
                    verdict = judgment["verdict"] if judgment else "unassessed"
                    counts[verdict] += 1
                    reason = judgment.get("reason", "") if judgment else "Not assessed"
                    tooltip = f'{row_value["name"]} × {column_value["name"]}: {verdict}. {reason}'
                    fill = COLORS[verdict]
                    if mode == "results" and verdict in {"ok", "unassessed"}:
                        fill = "#ffffff"
                    parts.append(_rect(x, y, cell, cell, fill, tooltip))
                    symbol = SYMBOLS[verdict]
                    if mode == "results" and verdict == "ok":
                        symbol = ""
                    if symbol:
                        parts.append(_text(x + cell / 2, y + cell / 2 + 1, symbol, anchor="middle", size=17, weight="bold"))
                    if judgment:
                        plotted.append(
                            {
                                "row": row_value["id"],
                                "column": column_value["id"],
                                "verdict": verdict,
                                "reason": judgment.get("reason", ""),
                            }
                        )
                else:
                    parts.append(_rect(x, y, cell, cell, COLORS["masked"]))
        row_offset += len(dim["values"])

    # Strong rules reveal the dimension-pair blocks without making every cell
    # visually heavy. Thin gray rules above remain the value-level grid.
    column_boundary = 0
    for dim in dimensions[:-1]:
        x = matrix_x + column_boundary * cell
        parts.append(
            f'<line x1="{x}" y1="{title_height}" x2="{x}" y2="{matrix_y + len(row_values) * cell}" '
            'stroke="#303030" stroke-width="2"/>'
        )
        column_boundary += len(dim["values"])
    x = matrix_x + len(column_values) * cell
    parts.append(
        f'<line x1="{x}" y1="{title_height}" x2="{x}" y2="{matrix_y + len(row_values) * cell}" '
        'stroke="#303030" stroke-width="2"/>'
    )

    row_boundary = 0
    for dim in dimensions[1:]:
        y = matrix_y + row_boundary * cell
        parts.append(
            f'<line x1="24" y1="{y}" x2="{matrix_x + len(column_values) * cell}" y2="{y}" '
            'stroke="#303030" stroke-width="2"/>'
        )
        row_boundary += len(dim["values"])
    y = matrix_y + len(row_values) * cell
    parts.append(
        f'<line x1="24" y1="{y}" x2="{matrix_x + len(column_values) * cell}" y2="{y}" '
        'stroke="#303030" stroke-width="2"/>'
    )

    legend_y = matrix_y + len(row_values) * cell + 34
    legend = [("incompatible", "Incompatible ×"), ("tension", "Tension !")]
    if mode == "assessment":
        legend.extend([("ok", "OK ✓"), ("unassessed", "Unassessed")])
    legend_x = 24
    for verdict, label in legend:
        parts.append(_rect(legend_x, legend_y - 11, 22, 22, COLORS[verdict]))
        parts.append(_text(legend_x + 30, legend_y, label, size=12))
        legend_x += 145

    parts.append("</svg>")
    return "\n".join(parts) + "\n", counts, plotted, len(row_values), len(column_values)


def plot_cca(
    store: Store,
    output: str | Path,
    mode: str = "assessment",
    cell_size: float = 0.34,
) -> dict[str, Any]:
    if mode not in {"assessment", "results"}:
        raise ZwickyError("CCA plot mode must be assessment or results")
    if cell_size <= 0:
        raise ZwickyError("CCA plot cell-size must be positive")
    dimensions = store.dimensions()
    if len(dimensions) < 2:
        raise ZwickyError("Add at least two dimensions before plotting the CCA matrix")

    output_path = Path(output).expanduser()
    if not output_path.is_absolute():
        output_path = store.workspace_path / output_path
    if output_path.suffix.lower() != ".svg":
        raise ZwickyError("CCA plot output must end in .svg")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    svg, counts, plotted, row_count, column_count = _svg_document(
        dimensions, latest_cca(store.cca()), mode, cell_size
    )
    output_path.write_text(svg, encoding="utf-8")
    data_path = output_path.with_suffix(".cca.json")
    data_path.write_text(
        json.dumps({"mode": mode, "counts": counts, "judgments": plotted}, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "path": str(output_path),
        "format": "svg",
        "mode": mode,
        "dimensions": len(dimensions),
        "rows": row_count,
        "columns": column_count,
        "counts": counts,
        "data": str(data_path),
    }


def plot_pareto(
    store: Store,
    assessment_ref: str,
    x_criterion: str,
    y_criterion: str,
    output: str | Path,
) -> dict[str, Any]:
    output_path = Path(output).expanduser()
    if not output_path.is_absolute():
        output_path = store.workspace_path / output_path
    if output_path.suffix.lower() != ".svg":
        raise ZwickyError("Pareto plot output must end in .svg")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    frontier = pareto_frontier(store, assessment_ref, [x_criterion, y_criterion])
    if not frontier["points"]:
        raise ZwickyError("No completely scored configurations are available for this Pareto plot")
    x_meta, y_meta = frontier["criteria"]
    x_id, y_id = x_meta["id"], y_meta["id"]
    x_values = [point["scores"][x_id] for point in frontier["points"]]
    y_values = [point["scores"][y_id] for point in frontier["points"]]
    x_min, x_max = min(x_values), max(x_values)
    y_min, y_max = min(y_values), max(y_values)
    if x_min == x_max:
        x_min, x_max = x_min - 0.5, x_max + 0.5
    if y_min == y_max:
        y_min, y_max = y_min - 0.5, y_max + 0.5
    x_pad = (x_max - x_min) * 0.08
    y_pad = (y_max - y_min) * 0.08
    x_min, x_max = x_min - x_pad, x_max + x_pad
    y_min, y_max = y_min - y_pad, y_max + y_pad

    width, height = 900, 620
    left, right, top, bottom = 100, 40, 70, 90
    plot_width, plot_height = width - left - right, height - top - bottom

    def px(value: float) -> float:
        return left + (value - x_min) / (x_max - x_min) * plot_width

    def py(value: float) -> float:
        return top + plot_height - (value - y_min) / (y_max - y_min) * plot_height

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _text(24, 30, "Pareto frontier", size=22, weight="bold"),
    ]
    for index in range(6):
        x_value = x_min + index * (x_max - x_min) / 5
        y_value = y_min + index * (y_max - y_min) / 5
        x = px(x_value)
        y = py(y_value)
        parts.append(f'<line x1="{x}" y1="{top}" x2="{x}" y2="{top + plot_height}" stroke="#e5e7eb"/>')
        parts.append(f'<line x1="{left}" y1="{y}" x2="{left + plot_width}" y2="{y}" stroke="#e5e7eb"/>')
        parts.append(_text(x, top + plot_height + 24, f"{x_value:.2g}", anchor="middle", size=11))
        parts.append(_text(left - 12, y, f"{y_value:.2g}", anchor="end", size=11))
    parts.append(f'<line x1="{left}" y1="{top + plot_height}" x2="{left + plot_width}" y2="{top + plot_height}" stroke="#303030" stroke-width="2"/>')
    parts.append(f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + plot_height}" stroke="#303030" stroke-width="2"/>')

    point_groups: dict[tuple[float, float, bool], list[dict[str, Any]]] = {}
    for point in frontier["points"]:
        key = (point["scores"][x_id], point["scores"][y_id], point["frontier"])
        point_groups.setdefault(key, []).append(point)
    grouped_points = [
        {"x": key[0], "y": key[1], "frontier": key[2], "points": points}
        for key, points in point_groups.items()
    ]
    frontier_points = sorted(
        [point for point in grouped_points if point["frontier"]],
        key=lambda point: point["x"],
    )
    if len(frontier_points) > 1:
        coordinates = " ".join(
            f'{px(point["x"])},{py(point["y"])}' for point in frontier_points
        )
        parts.append(f'<polyline points="{coordinates}" fill="none" stroke="#428a5f" stroke-width="2.5"/>')

    if len(frontier_points) <= 10:
        label_keys = {(point["x"], point["y"]) for point in frontier_points}
    else:
        labeled = [frontier_points[0], frontier_points[-1]]
        for candidate in frontier_points[1:-1]:
            candidate_x, candidate_y = px(candidate["x"]), py(candidate["y"])
            if all(
                ((candidate_x - px(existing["x"])) ** 2 + (candidate_y - py(existing["y"])) ** 2) ** 0.5 >= 60
                for existing in labeled
            ):
                labeled.append(candidate)
            if len(labeled) == 10:
                break
        label_keys = {(point["x"], point["y"]) for point in labeled}

    for group in sorted(grouped_points, key=lambda item: item["frontier"]):
        x = px(group["x"])
        y = py(group["y"])
        fill = "#428a5f" if group["frontier"] else "#94a3b8"
        opacity = "1" if group["frontier"] else "0.38"
        radius = (7 if group["frontier"] else 5) + min(4, len(group["points"]) // 3)
        details = " | ".join(
            f'{point["config_id"]}: {", ".join(point["values"])}' for point in group["points"]
        )
        tooltip = (
            f'{x_meta["name"]}={group["x"]}, {y_meta["name"]}={group["y"]}; {details}'
        )
        parts.append(
            f'<g><title>{escape(tooltip)}</title><circle cx="{x}" cy="{y}" r="{radius}" '
            f'fill="{fill}" fill-opacity="{opacity}" stroke="white" stroke-width="1.5"/></g>'
        )
        if group["frontier"] and (group["x"], group["y"]) in label_keys:
            label = (
                group["points"][0]["config_id"]
                if len(group["points"]) == 1
                else f'{len(group["points"])} configs'
            )
            parts.append(_text(x + 10, y - 11, label, size=10, weight="bold"))

    x_direction = "higher is better" if x_meta["direction"] == "maximize" else "lower is better"
    y_direction = "higher is better" if y_meta["direction"] == "maximize" else "lower is better"
    parts.append(_text(left + plot_width / 2, height - 34, f'{x_meta["name"]} ({x_direction})', anchor="middle", size=14, weight="bold"))
    y_x, y_y = 28, top + plot_height / 2
    parts.append(_text(y_x, y_y, f'{y_meta["name"]} ({y_direction})', anchor="middle", size=14, weight="bold", transform=f"rotate(-90 {y_x} {y_y})"))
    parts.append(f'<circle cx="{width - 205}" cy="30" r="6" fill="#428a5f"/>')
    parts.append(_text(width - 195, 30, "frontier", size=12))
    parts.append(f'<circle cx="{width - 120}" cy="30" r="5" fill="#94a3b8" fill-opacity="0.45"/>')
    parts.append(_text(width - 110, 30, "dominated", size=12))
    parts.append("</svg>")
    output_path.write_text("\n".join(parts) + "\n", encoding="utf-8")

    data_path = output_path.with_suffix(".pareto.json")
    data_path.write_text(json.dumps(frontier, indent=2) + "\n", encoding="utf-8")
    return {
        "path": str(output_path),
        "data": str(data_path),
        "assessment": assessment_ref,
        "x": x_id,
        "y": y_id,
        "configurations": frontier["configurations"],
        "frontier_count": frontier["frontier_count"],
    }
