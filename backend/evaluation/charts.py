"""Deterministic standalone SVG chart generators for research evaluation outputs."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any


def generate_retrieval_metrics_chart(summaries: dict[str, Any], output_path: Path) -> None:
    """Generate SVG bar chart comparing MRR and Precision@K across ablation modes."""
    modes = ["faiss_only", "bm25_only", "hybrid", "hybrid_kg"]
    labels = ["FAISS Only", "BM25 Only", "Hybrid", "Hybrid + KG"]
    metrics = ["mrr", "precision_at_1", "precision_at_3", "precision_at_5", "recall_at_5"]
    metric_labels = ["MRR", "P@1", "P@3", "P@5", "R@5"]
    colors = ["#3b82f6", "#10b981", "#8b5cf6", "#f59e0b", "#ec4899"]

    width, height = 800, 480
    margin_left, margin_right, margin_top, margin_bottom = 80, 40, 70, 100
    plot_width = width - margin_left - margin_right
    plot_height = height - margin_top - margin_bottom

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" height="100%" style="background:#ffffff; font-family:-apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, Helvetica, Arial, sans-serif;">',
        f'  <text x="{width/2}" y="36" text-anchor="middle" font-size="20" font-weight="700" fill="#0f172a">Retrieval Ablation Comparison across Evaluation Modes</text>',
        f'  <text x="{width/2}" y="56" text-anchor="middle" font-size="13" fill="#64748b">Mean Reciprocal Rank (MRR), Precision@K, and Recall@5 on MEMORA Corpus</text>',
    ]

    # Y-axis gridlines (0.0 to 1.0)
    for y_val in [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]:
        y_pos = margin_top + plot_height - (y_val * plot_height)
        svg.append(f'  <line x1="{margin_left}" y1="{y_pos}" x2="{width - margin_right}" y2="{y_pos}" stroke="#e2e8f0" stroke-width="1" stroke-dasharray="{"0" if y_val == 0 else "4 4"}" />')
        svg.append(f'  <text x="{margin_left - 12}" y="{y_pos + 4}" text-anchor="end" font-size="11" fill="#64748b">{y_val:.1f}</text>')

    # Bars
    num_groups = len(modes)
    group_width = plot_width / num_groups
    bar_width = (group_width * 0.75) / len(metrics)

    for g_idx, mode in enumerate(modes):
        mode_data = summaries.get(mode, {})
        group_center_x = margin_left + (g_idx * group_width) + (group_width / 2)
        group_start_x = group_center_x - ((len(metrics) * bar_width) / 2)

        for m_idx, metric_key in enumerate(metrics):
            val = float(mode_data.get(metric_key, 0.0))
            bar_h = val * plot_height
            bar_x = group_start_x + (m_idx * bar_width)
            bar_y = margin_top + plot_height - bar_h

            color = colors[m_idx % len(colors)]
            svg.append(f'  <rect x="{bar_x:.1f}" y="{bar_y:.1f}" width="{bar_width - 2:.1f}" height="{bar_h:.1f}" rx="3" fill="{color}" />')
            if val > 0.05:
                svg.append(f'  <text x="{bar_x + (bar_width - 2)/2:.1f}" y="{bar_y - 4:.1f}" text-anchor="middle" font-size="10" font-weight="600" fill="#334155">{val:.2f}</text>')

        # Group label
        svg.append(f'  <text x="{group_center_x}" y="{margin_top + plot_height + 25}" text-anchor="middle" font-size="13" font-weight="600" fill="#1e293b">{labels[g_idx]}</text>')

    # Legend
    legend_y = height - 30
    legend_start_x = margin_left + 40
    for idx, (m_label, color) in enumerate(zip(metric_labels, colors)):
        lx = legend_start_x + (idx * 130)
        svg.append(f'  <rect x="{lx}" y="{legend_y}" width="14" height="14" rx="2" fill="{color}" />')
        svg.append(f'  <text x="{lx + 20}" y="{legend_y + 11}" font-size="12" fill="#334155">{m_label}</text>')

    svg.append('</svg>')
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(svg), encoding="utf-8")


def generate_retrieval_latency_chart(summaries: dict[str, Any], output_path: Path) -> None:
    """Generate SVG bar chart comparing Median and P95 latency (ms) across retrieval modes."""
    modes = ["faiss_only", "bm25_only", "hybrid", "hybrid_kg"]
    labels = ["FAISS Only", "BM25 Only", "Hybrid", "Hybrid + KG"]

    width, height = 750, 420
    margin_left, margin_right, margin_top, margin_bottom = 80, 40, 70, 70
    plot_width = width - margin_left - margin_right
    plot_height = height - margin_top - margin_bottom

    # Find max latency across modes
    max_lat = 10.0
    for m in modes:
        stats = summaries.get(m, {}).get("latency_stats", {})
        p95 = stats.get("p95", 0.0)
        if p95 > max_lat:
            max_lat = p95
    # Round up max_lat to nearest multiple of 20 or 50
    max_axis = float(((int(max_lat) // 20) + 1) * 20)

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" height="100%" style="background:#ffffff; font-family:-apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, Helvetica, Arial, sans-serif;">',
        f'  <text x="{width/2}" y="36" text-anchor="middle" font-size="20" font-weight="700" fill="#0f172a">Retrieval Latency Profiling (Median vs P95)</text>',
        f'  <text x="{width/2}" y="56" text-anchor="middle" font-size="13" fill="#64748b">Latency in milliseconds (lower is faster) measured across evaluation queries</text>',
    ]

    # Gridlines
    num_ticks = 5
    for i in range(num_ticks + 1):
        lat_val = (max_axis / num_ticks) * i
        y_pos = margin_top + plot_height - ((lat_val / max_axis) * plot_height)
        svg.append(f'  <line x1="{margin_left}" y1="{y_pos}" x2="{width - margin_right}" y2="{y_pos}" stroke="#e2e8f0" stroke-width="1" stroke-dasharray="{"0" if i == 0 else "4 4"}" />')
        svg.append(f'  <text x="{margin_left - 12}" y="{y_pos + 4}" text-anchor="end" font-size="11" fill="#64748b">{lat_val:.0f} ms</text>')

    # Grouped bars: Median (teal) and P95 (amber)
    num_groups = len(modes)
    group_width = plot_width / num_groups
    bar_width = (group_width * 0.6) / 2

    for g_idx, mode in enumerate(modes):
        stats = summaries.get(mode, {}).get("latency_stats", {})
        med = float(stats.get("median", 0.0))
        p95 = float(stats.get("p95", 0.0))

        group_center_x = margin_left + (g_idx * group_width) + (group_width / 2)
        x_med = group_center_x - bar_width - 2
        x_p95 = group_center_x + 2

        h_med = (med / max_axis) * plot_height
        h_p95 = (p95 / max_axis) * plot_height

        y_med = margin_top + plot_height - h_med
        y_p95 = margin_top + plot_height - h_p95

        # Median Bar
        svg.append(f'  <rect x="{x_med:.1f}" y="{y_med:.1f}" width="{bar_width:.1f}" height="{h_med:.1f}" rx="3" fill="#0d9488" />')
        svg.append(f'  <text x="{x_med + bar_width/2:.1f}" y="{y_med - 5:.1f}" text-anchor="middle" font-size="11" font-weight="600" fill="#0f766e">{med:.1f}</text>')

        # P95 Bar
        svg.append(f'  <rect x="{x_p95:.1f}" y="{y_p95:.1f}" width="{bar_width:.1f}" height="{h_p95:.1f}" rx="3" fill="#f59e0b" />')
        svg.append(f'  <text x="{x_p95 + bar_width/2:.1f}" y="{y_p95 - 5:.1f}" text-anchor="middle" font-size="11" font-weight="600" fill="#d97706">{p95:.1f}</text>')

        # Label
        svg.append(f'  <text x="{group_center_x}" y="{margin_top + plot_height + 25}" text-anchor="middle" font-size="13" font-weight="600" fill="#1e293b">{labels[g_idx]}</text>')

    # Legend
    legend_y = height - 25
    svg.append(f'  <rect x="{width/2 - 120}" y="{legend_y}" width="14" height="14" rx="2" fill="#0d9488" />')
    svg.append(f'  <text x="{width/2 - 98}" y="{legend_y + 11}" font-size="12" fill="#334155">Median Latency</text>')
    svg.append(f'  <rect x="{width/2 + 20}" y="{legend_y}" width="14" height="14" rx="2" fill="#f59e0b" />')
    svg.append(f'  <text x="{width/2 + 42}" y="{legend_y + 11}" font-size="12" fill="#334155">P95 Latency</text>')

    svg.append('</svg>')
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(svg), encoding="utf-8")


def generate_ablation_comparison_chart(summaries: dict[str, Any], output_path: Path) -> None:
    """Generate SVG comparison chart showing MRR vs Latency trade-offs."""
    width, height = 750, 440
    margin_left, margin_right, margin_top, margin_bottom = 80, 50, 70, 70
    plot_width = width - margin_left - margin_right
    plot_height = height - margin_top - margin_bottom

    modes = ["faiss_only", "bm25_only", "hybrid", "hybrid_kg"]
    labels = ["FAISS Only", "BM25 Only", "Hybrid", "Hybrid + KG"]
    colors = ["#3b82f6", "#10b981", "#8b5cf6", "#f59e0b"]

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" height="100%" style="background:#ffffff; font-family:-apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, Helvetica, Arial, sans-serif;">',
        f'  <text x="{width/2}" y="36" text-anchor="middle" font-size="20" font-weight="700" fill="#0f172a">Ablation Quality vs Latency Frontier</text>',
        f'  <text x="{width/2}" y="56" text-anchor="middle" font-size="13" fill="#64748b">Retrieval Quality (MRR, Y-axis) vs Median Latency (ms, X-axis)</text>',
    ]

    # Find max median latency
    max_lat = max(float(summaries.get(m, {}).get("latency_stats", {}).get("median", 10.0)) for m in modes)
    max_x = float(((int(max_lat) // 10) + 1) * 10)

    # Gridlines X
    for x_val in range(0, int(max_x) + 1, 10):
        x_pos = margin_left + ((x_val / max_x) * plot_width)
        svg.append(f'  <line x1="{x_pos}" y1="{margin_top}" x2="{x_pos}" y2="{margin_top + plot_height}" stroke="#f1f5f9" stroke-width="1" />')
        svg.append(f'  <text x="{x_pos}" y="{margin_top + plot_height + 20}" text-anchor="middle" font-size="11" fill="#64748b">{x_val} ms</text>')

    # Gridlines Y (0.0 to 1.0)
    for y_val in [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]:
        y_pos = margin_top + plot_height - (y_val * plot_height)
        svg.append(f'  <line x1="{margin_left}" y1="{y_pos}" x2="{width - margin_right}" y2="{y_pos}" stroke="#e2e8f0" stroke-width="1" />')
        svg.append(f'  <text x="{margin_left - 12}" y="{y_pos + 4}" text-anchor="end" font-size="11" fill="#64748b">{y_val:.1f}</text>')

    # Points and labels
    for idx, mode in enumerate(modes):
        mode_data = summaries.get(mode, {})
        mrr = float(mode_data.get("mrr", 0.0))
        lat = float(mode_data.get("latency_stats", {}).get("median", 0.0))

        cx = margin_left + ((lat / max_x) * plot_width)
        cy = margin_top + plot_height - (mrr * plot_height)
        color = colors[idx]

        # Draw circle point
        svg.append(f'  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="12" fill="{color}" fill-opacity="0.25" stroke="{color}" stroke-width="3" />')
        svg.append(f'  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="{color}" />')

        # Text tag
        offset_y = -18 if idx % 2 == 0 else 24
        svg.append(f'  <text x="{cx:.1f}" y="{cy + offset_y:.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="#1e293b">{labels[idx]}</text>')
        svg.append(f'  <text x="{cx:.1f}" y="{cy + offset_y + 14:.1f}" text-anchor="middle" font-size="10" fill="#64748b">MRR: {mrr:.2f} | {lat:.1f}ms</text>')

    svg.append('</svg>')
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(svg), encoding="utf-8")


def generate_answerability_confusion_chart(answer_eval: dict[str, Any], output_path: Path) -> None:
    """Generate SVG chart showing answerability distribution and abstention rate."""
    width, height = 750, 420
    margin_left, margin_right, margin_top, margin_bottom = 80, 40, 70, 70
    plot_width = width - margin_left - margin_right
    plot_height = height - margin_top - margin_bottom

    categories = ["single_document_answerable", "multi_document_answerable", "knowledge_graph_answerable", "partially_answerable", "unanswerable_abstention"]
    cat_labels = ["Single Doc", "Multi-Doc", "KG Answerable", "Partially Ans.", "Abstention (Unans.)"]

    query_results = answer_eval.get("query_results", [])
    cat_counts: dict[str, dict[str, int]] = {c: {"total": 0, "correct": 0} for c in categories}

    for r in query_results:
        cat = r.get("category", "")
        if cat in cat_counts:
            cat_counts[cat]["total"] += 1
            if r.get("answerability_match"):
                cat_counts[cat]["correct"] += 1

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" height="100%" style="background:#ffffff; font-family:-apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, Helvetica, Arial, sans-serif;">',
        f'  <text x="{width/2}" y="36" text-anchor="middle" font-size="20" font-weight="700" fill="#0f172a">Answerability Classification &amp; Abstention Accuracy</text>',
        f'  <text x="{width/2}" y="56" text-anchor="middle" font-size="13" fill="#64748b">Accuracy percentage by question category across {len(query_results)} evaluation queries</text>',
    ]

    # Y-axis (0% to 100%)
    for pct in [0, 20, 40, 60, 80, 100]:
        y_pos = margin_top + plot_height - ((pct / 100.0) * plot_height)
        svg.append(f'  <line x1="{margin_left}" y1="{y_pos}" x2="{width - margin_right}" y2="{y_pos}" stroke="#e2e8f0" stroke-width="1" stroke-dasharray="{"0" if pct == 0 else "4 4"}" />')
        svg.append(f'  <text x="{margin_left - 12}" y="{y_pos + 4}" text-anchor="end" font-size="11" fill="#64748b">{pct}%</text>')

    num_bars = len(categories)
    col_width = plot_width / num_bars
    bar_w = col_width * 0.55

    colors = ["#3b82f6", "#8b5cf6", "#10b981", "#f59e0b", "#06b6d4"]

    for idx, (cat, label) in enumerate(zip(categories, cat_labels)):
        data = cat_counts[cat]
        tot = data["total"]
        cor = data["correct"]
        acc = (cor / tot * 100.0) if tot > 0 else 0.0

        cx = margin_left + (idx * col_width) + (col_width / 2)
        bx = cx - (bar_w / 2)
        bh = (acc / 100.0) * plot_height
        by = margin_top + plot_height - bh
        color = colors[idx % len(colors)]

        svg.append(f'  <rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="4" fill="{color}" />')
        svg.append(f'  <text x="{cx:.1f}" y="{by - 6:.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="#1e293b">{acc:.1f}%</text>')
        svg.append(f'  <text x="{cx:.1f}" y="{margin_top + plot_height + 22}" text-anchor="middle" font-size="11" font-weight="600" fill="#334155">{label}</text>')
        svg.append(f'  <text x="{cx:.1f}" y="{margin_top + plot_height + 38}" text-anchor="middle" font-size="10" fill="#64748b">({cor}/{tot})</text>')

    svg.append('</svg>')
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(svg), encoding="utf-8")
