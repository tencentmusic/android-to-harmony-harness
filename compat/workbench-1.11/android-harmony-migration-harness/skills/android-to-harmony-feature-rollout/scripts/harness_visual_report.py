"""Optional, offline visual artifacts. This module never decides acceptance."""
from __future__ import annotations

import hashlib
import html
import json
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


def load_image(record: dict) -> Image.Image:
    path = Path(record["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
        raise ValueError("Visual report input changed after comparison")
    with Image.open(path) as image:
        return image.convert("RGB")


def make_heatmap(reference: Image.Image, candidate: Image.Image, masks: list[dict]) -> Image.Image:
    left = np.asarray(reference, dtype=np.float32)
    right = np.asarray(candidate, dtype=np.float32)
    if left.shape != right.shape:
        raise ValueError("Visual report images must have identical dimensions")
    # Fixed RGB MAE scale across runs; never auto-amplify a near-identical pair.
    error = np.mean(np.abs(left - right), axis=2) / 255.0
    alpha = np.minimum(error * 3.0, 0.85)[..., None]
    base = (left + right) / 2.0
    pixels = base * (1.0 - alpha) + np.array([255, 0, 0]) * alpha
    for mask in masks:
        x, y, w, h = (mask[key] for key in ("x", "y", "width", "height"))
        pixels[y:y + h, x:x + w] = 160
    return Image.fromarray(np.rint(pixels).astype(np.uint8))


def make_comparison_sheet(images: list[Image.Image], rois: list[dict], results: list[dict]) -> Image.Image:
    width, height = images[0].size
    scale = min(1.0, 360 / width, 780 / height)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    column_width = max(100, size[0])
    sheet = Image.new("RGB", (column_width * 3, size[1] + 28), "white")
    draw = ImageDraw.Draw(sheet)
    statuses = {item["id"]: item["status"] for item in results}
    colors = {"passed": "#16803d", "failed": "#dc2626", "unresolved": "#b77900"}
    for index, (label, source) in enumerate(zip(("Reference", "Harmony", "Difference"), images)):
        x_offset = index * column_width + (column_width - size[0]) // 2
        sheet.paste(source.resize(size, Image.Resampling.LANCZOS), (x_offset, 28))
        draw.text((index * column_width + 4, 7), label, fill="black")
        for roi_index, roi in enumerate(rois, 1):
            x = x_offset + round(roi["x"] * scale)
            y = 28 + round(roi["y"] * scale)
            x2 = max(x, x_offset + round((roi["x"] + roi["width"]) * scale) - 1)
            y2 = max(y, 28 + round((roi["y"] + roi["height"]) * scale) - 1)
            color = colors.get(statuses.get(roi["id"]), "#b77900")
            draw.rectangle((x, y, x2, y2), outline=color, width=2)
            draw.text((x + 2, y + 2), str(roi_index), fill=color)
    return sheet


def write_report(*, report_path: Path, report: dict, sources: dict, region_state: dict) -> dict:
    """Create a fresh artifact directory so partial writes cannot expose an old report."""
    candidate = load_image(sources["harmony"])
    if candidate.size != (report["viewport"]["width"], report["viewport"]["height"]):
        raise ValueError("Visual report viewport differs from comparison")
    output = Path(tempfile.mkdtemp(prefix=report_path.stem[:60] + ".visual-", dir=report_path.parent))
    candidate.save(output / "harmony.png")
    escape = lambda value: html.escape(str(value), quote=True)
    sections, artifacts = [], []
    for index, comparison in enumerate(report["comparisons"], 1):
        source_name = comparison["pair"].removesuffix("_to_harmony")
        reference = load_image(sources[source_name])
        heatmap = make_heatmap(reference, candidate, report["masks"])
        reference_name = f"pair-{index}-reference.png"
        heatmap_name = f"pair-{index}-heatmap.png"
        sheet_name = f"pair-{index}-comparison.png"
        reference.save(output / reference_name)
        heatmap.save(output / heatmap_name)
        make_comparison_sheet(
            [reference, candidate, heatmap], region_state["required_rois"], comparison["required_rois"]
        ).save(output / sheet_name)
        rows = []
        for number, roi in enumerate(comparison["required_rois"], 1):
            score = "unresolved" if roi["score"] is None else f"{roi['score']:.4f}"
            rows.append(f"<tr><td>{number}</td><td>{escape(roi['id'])}</td>"
                        f"<td>{escape(roi['status'])}</td><td>{score}</td>"
                        f"<td>{roi['normalized_mae']:.4f}</td></tr>")
        sections.append(
            f"<section><h2>{escape(comparison['pair'])}: {escape(comparison['status'])}</h2>"
            f"<p>SSIM {comparison['score']:.4f} / minimum {comparison['threshold']}; "
            f"MAE {comparison['normalized_mae']:.4f} / maximum {comparison['maximum_normalized_mae']}</p>"
            f"<a href='{sheet_name}'><img src='{sheet_name}' alt='Reference, Harmony and difference with numbered ROIs'></a>"
            f"<p><a href='{reference_name}'>Reference</a> &middot; <a href='harmony.png'>Harmony</a> &middot; "
            f"<a href='{heatmap_name}'>Heatmap</a></p>"
            "<div class='table-scroll'><table><thead><tr><th>#</th><th>ROI</th><th>Status</th><th>SSIM</th><th>MAE</th>"
            f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div></section>"
        )
        artifacts.append({"pair": comparison["pair"], "reference": reference_name,
                          "heatmap": heatmap_name, "comparison": sheet_name})
    metadata = {
        "schema_version": 1, "state_id": report["state_id"], "generated_at": report["generated_at"],
        "comparison_report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
        "inputs": report["inputs"], "viewport": report["viewport"], "masks": report["masks"],
        "required_rois": region_state["required_rois"], "pairs": artifacts,
        "renderer_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    (output / "artifacts.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    title = "Visual comparison: " + escape(report["state_id"])
    document = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{title}</title><style>"
        "*{box-sizing:border-box}body{margin:0;padding:24px;font:14px/1.5 system-ui,sans-serif;color:#202124;background:#fff}"
        "main{max-width:1160px;margin:auto}h1{font-size:24px}h2{font-size:18px}section{padding:20px 0;border-top:1px solid #ddd}"
        "img{display:block;max-width:100%;height:auto}a{color:#086b90}p,h1,h2,td{overflow-wrap:anywhere}"
        ".table-scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{padding:8px;text-align:left;border-bottom:1px solid #ddd}"
        "pre{white-space:pre-wrap;overflow-wrap:anywhere}@media(max-width:600px){body{padding:12px}}"
        "</style></head><body><main>"
        f"<h1>{title}</h1><p>Automatic check: <strong>{escape(report['status'])}</strong> &middot; {escape(report['generated_at'])}</p>"
        "<p>Red: pixel difference. Gray: excluded mask. ROI outlines: green passed, red failed, amber unresolved. "
        "Heat intensity is not defect severity. Acceptance remains in the Harness comparison and human review.</p>"
        "<p><a href='artifacts.json'>Artifact metadata</a></p>"
        + "".join(sections)
        + "<details><summary>Component checks</summary><pre>"
        + escape(json.dumps(report["component_checks"], ensure_ascii=False, indent=2))
        + "</pre></details></main></body></html>"
    )
    (output / "index.html").write_text(document, encoding="utf-8")
    return {"status": "generated", "index": str(output / "index.html"),
            "metadata": str(output / "artifacts.json"), "directory": str(output)}
