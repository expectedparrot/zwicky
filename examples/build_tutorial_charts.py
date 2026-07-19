#!/usr/bin/env python3
"""Build the tutorial's hot-dog charts from analyzed Zwicky artifacts."""

from __future__ import annotations

import argparse
import html
import json
import math
from collections import defaultdict
from pathlib import Path


GREEN = "#428a5f"
DARK = "#214d35"
MID = "#5ba97a"
ORANGE = "#d88731"
BLUE = "#477da8"
INK = "#17231c"
MUTED = "#66736b"
GRID = "#dce3de"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def svg_document(width: int, height: int, body: str, title: str) -> str:
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">
<rect width="100%" height="100%" fill="#fff"/>
<style>text{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;fill:{INK}}}.title{{font-family:Georgia,"Times New Roman",serif;font-size:24px;font-weight:600}}.sub{{font-size:13px;fill:{MUTED}}}.axis{{font-size:12px;fill:{MUTED}}}.label{{font-size:13px}}.small{{font-size:11px;fill:{MUTED}}}</style>
{body}
</svg>
'''


def write_twin_heatmap(scores: list[dict], output: Path) -> None:
    people = ["Traditionalists", "Adventurous diners", "Health-conscious diners"]
    criteria = [
        ("purchase_intent", "Purchase intent ↑"),
        ("novelty", "Novelty ↑"),
    ]
    grouped: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in scores:
        grouped[(row["stakeholder"], row["criterion_id"])].append(float(row["score"]))
    x0, y0, cw, ch = 285, 112, 225, 78
    out = ['<text class="title" x="32" y="38">Criterion-specific evaluator panels</text>',
           '<text class="sub" x="32" y="64">Consumer means for preference criteria; one food-service expert mean for operational cost</text>']
    for j, (_, label) in enumerate(criteria):
        out.append(f'<text class="label" text-anchor="middle" x="{x0+j*cw+cw/2}" y="92">{label}</text>')
    for i, person in enumerate(people):
        out.append(f'<text class="label" text-anchor="end" x="{x0-18}" y="{y0+i*ch+ch/2+5}">{person}</text>')
        for j, (criterion, _) in enumerate(criteria):
            values = grouped[(person, criterion)]
            mean = sum(values) / len(values)
            t = (mean - 1) / 6
            # Pale-to-green scale; color communicates magnitude, number remains authoritative.
            r = round(244 + (66 - 244) * t)
            g = round(247 + (138 - 247) * t)
            b = round(245 + (95 - 245) * t)
            fg = "#fff" if t > .53 else INK
            x, y = x0 + j*cw, y0 + i*ch
            out.append(f'<rect x="{x}" y="{y}" width="{cw}" height="{ch}" fill="rgb({r},{g},{b})" stroke="#fff" stroke-width="5" rx="8"/>')
            out.append(f'<text x="{x+cw/2}" y="{y+ch/2+8}" text-anchor="middle" style="font-size:25px;font-weight:700;fill:{fg}">{mean:.2f}</text>')
    expert_values = grouped[("Food-service operations expert", "operational_cost")]
    expert_mean = sum(expert_values) / len(expert_values)
    out.append('<rect x="285" y="365" width="450" height="74" rx="8" fill="#f0f7f2" stroke="#428a5f"/>')
    out.append('<text class="label" x="305" y="393">Food-service operations expert · Operational cost ↓</text>')
    out.append(f'<text x="705" y="414" text-anchor="end" style="font-size:26px;font-weight:700;fill:{DARK}">{expert_mean:.2f}</text>')
    out.append('<text class="small" x="305" y="419">One rating per configuration; lower raw values mean lower estimated cost.</text>')
    output.write_text(svg_document(860, 465, "\n".join(out), "Criterion-specific evaluator panels"))


def write_value_profiles(scores: list[dict], ranking: list[dict], output: Path) -> None:
    config_values = {row["config_id"]: row["value_ids"] for row in ranking}
    people = ["Traditionalists", "Adventurous diners", "Health-conscious diners"]
    colors = [ORANGE, GREEN, BLUE]
    value_order = [
        ("Bun", ["bun.classic", "bun.pretzel", "bun.gluten-free"]),
        ("Sausage", ["sausage.beef", "sausage.chicken", "sausage.veggie"]),
        ("Topping", ["topping.onions", "topping.chili", "topping.slaw"]),
        ("Service", ["service-style.street-cart", "service-style.fast-casual", "service-style.premium-plated"]),
    ]
    names = {v.split(".", 1)[1]: v.split(".", 1)[1].replace("-", " ").title() for _, vals in value_order for v in vals}
    grouped: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in scores:
        if row["criterion_id"] != "purchase_intent":
            continue
        for value_id in config_values[row["config_id"]]:
            grouped[(row["stakeholder"], value_id)].append(float(row["score"]))
    left, right, top, step = 205, 850, 118, 38
    xmin, xmax = 2.5, 5.8
    sx = lambda v: left + (v-xmin)/(xmax-xmin)*(right-left)
    out = ['<text class="title" x="32" y="38">Purchase intent by morphological value and twin</text>',
           '<text class="sub" x="32" y="64">Each dot averages every feasible hot dog containing that value</text>']
    for tick in [3, 4, 5]:
        x = sx(tick); out.append(f'<line x1="{x}" y1="92" x2="{x}" y2="615" stroke="{GRID}"/>')
        out.append(f'<text class="axis" text-anchor="middle" x="{x}" y="638">{tick}</text>')
    row_i = 0
    for dim, vals in value_order:
        y = top + row_i*step
        out.append(f'<text x="32" y="{y-13}" style="font-size:12px;font-weight:700;fill:{DARK}">{dim.upper()}</text>')
        for value_id in vals:
            y = top + row_i*step
            out.append(f'<text class="label" text-anchor="end" x="{left-18}" y="{y+4}">{names[value_id.split(".",1)[1]]}</text>')
            out.append(f'<line x1="{left}" y1="{y}" x2="{right}" y2="{y}" stroke="#eef1ef"/>')
            for idx, person in enumerate(people):
                vals_ = grouped[(person, value_id)]
                mean = sum(vals_) / len(vals_)
                out.append(f'<circle cx="{sx(mean):.1f}" cy="{y+(idx-1)*7}" r="5.5" fill="{colors[idx]}" stroke="#fff" stroke-width="1"><title>{html.escape(person)}: {mean:.2f}</title></circle>')
            row_i += 1
        row_i += .45
    for idx, person in enumerate(people):
        x = 230 + idx*205
        out.append(f'<circle cx="{x}" cy="675" r="6" fill="{colors[idx]}"/><text class="label" x="{x+12}" y="680">{person}</text>')
    out.append('<text class="axis" text-anchor="middle" x="528" y="638">Mean purchase-intent rating →</text>')
    output.write_text(svg_document(900, 710, "\n".join(out), "Purchase intent by value and twin"))


def write_model_fit(project: Path, ranking: list[dict], output: Path) -> None:
    observed = {row["config_id"]: row["criterion_means"].get("purchase_intent") for row in ranking}
    models = [
        ("model-270f49de", "Initial model · 14 configurations"),
        ("model-a144d834", "Pooled refit · 26 configurations"),
    ]
    panels = [(70, 115, 350, 350), (495, 115, 350, 350)]
    lo, hi = 2.8, 5.6
    out = ['<text class="title" x="32" y="38">Fitted purchase-intent models against all 72 outcomes</text>',
           '<text class="sub" x="32" y="64">Green points were available to that fit; gray points were held out in the adaptive replay</text>']
    for (model_id, label), (x0, y0, w, h) in zip(models, panels):
        manifest = json.loads((project / ".zwicky/models" / model_id / "manifest.json").read_text())
        predictions = read_jsonl(project / ".zwicky/models" / model_id / "predictions.jsonl")
        training = set(manifest["training_ids"])
        held_sq, all_sq, held_n, all_n = 0.0, 0.0, 0, 0
        sx = lambda v: x0 + (v-lo)/(hi-lo)*w
        sy = lambda v: y0+h - (v-lo)/(hi-lo)*h
        out.append(f'<text x="{x0}" y="{y0-25}" style="font-size:16px;font-weight:700">{label}</text>')
        for tick in [3, 4, 5]:
            out.append(f'<line x1="{sx(tick)}" y1="{y0}" x2="{sx(tick)}" y2="{y0+h}" stroke="{GRID}"/>')
            out.append(f'<line x1="{x0}" y1="{sy(tick)}" x2="{x0+w}" y2="{sy(tick)}" stroke="{GRID}"/>')
            out.append(f'<text class="axis" text-anchor="middle" x="{sx(tick)}" y="{y0+h+20}">{tick}</text>')
            out.append(f'<text class="axis" text-anchor="end" x="{x0-10}" y="{sy(tick)+4}">{tick}</text>')
        out.append(f'<line x1="{sx(lo)}" y1="{sy(lo)}" x2="{sx(hi)}" y2="{sy(hi)}" stroke="{DARK}" stroke-dasharray="5 5"/>')
        for row in predictions:
            cid = row["config_id"]
            if cid not in observed or observed[cid] is None:
                continue
            obs, pred = observed[cid], row["mean"]
            err = pred-obs; all_sq += err*err; all_n += 1
            if cid not in training: held_sq += err*err; held_n += 1
            fill = GREEN if cid in training else "#aeb8b1"
            opacity = 1 if cid in training else .66
            out.append(f'<circle cx="{sx(obs):.1f}" cy="{sy(pred):.1f}" r="5" fill="{fill}" fill-opacity="{opacity}" stroke="#fff"><title>{cid}: observed {obs:.2f}, predicted {pred:.2f}, epistemic SD {row["epistemic_std"]:.2f}</title></circle>')
        held_rmse = math.sqrt(held_sq/held_n)
        all_rmse = math.sqrt(all_sq/all_n)
        out.append(f'<text class="small" x="{x0}" y="{y0+h+52}">All-72 RMSE {all_rmse:.3f} · held-out RMSE {held_rmse:.3f}</text>')
    out.append('<text class="axis" text-anchor="middle" x="460" y="535">Observed mean purchase intent →</text>')
    out.append('<text class="axis" text-anchor="middle" transform="rotate(-90 18 290)" x="18" y="290">Predicted mean →</text>')
    out.append(f'<circle cx="286" cy="575" r="6" fill="{GREEN}"/><text class="label" x="299" y="580">training configuration</text><circle cx="487" cy="575" r="6" fill="#aeb8b1"/><text class="label" x="500" y="580">held-out configuration</text>')
    output.write_text(svg_document(900, 615, "\n".join(out), "Initial and pooled fitted model diagnostics"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assessment = args.project / ".zwicky/utility/assessments/utility-735de643"
    analysis = json.loads((assessment / "analysis.json").read_text())
    scores = read_jsonl(Path(analysis["scores"]))
    ranking = read_jsonl(Path(analysis["ranking"]))
    args.output.mkdir(parents=True, exist_ok=True)
    write_twin_heatmap(scores, args.output / "hot-dog-twin-ratings.svg")
    write_value_profiles(scores, ranking, args.output / "hot-dog-value-profiles.svg")
    write_model_fit(args.project, ranking, args.output / "hot-dog-model-fit.svg")


if __name__ == "__main__":
    main()
