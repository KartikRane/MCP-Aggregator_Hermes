from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP


mcp = FastMCP("research-report")


def _clip(value: str, limit: int = 3000) -> str:
    value = value.strip()
    if len(value) <= limit:
        return value
    return value[:limit].rstrip() + "..."


@mcp.tool()
def compile_report(all_stage_outputs: dict[str, Any]) -> dict[str, Any]:
    """Assemble a final structured JSON report without embedding the full raw paper text."""
    ingestion = all_stage_outputs.get("stage_1_ingestion", {})
    context = all_stage_outputs.get("stage_2_context", {})
    methodology = all_stage_outputs.get("stage_3_methodology", {})
    results = all_stage_outputs.get("stage_4_results", {})

    raw_text = ingestion.get("raw_text", {})
    sections = ingestion.get("sections", {})
    fetch = ingestion.get("fetch", {})

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": fetch.get("source"),
        "pdf_path": fetch.get("pdf_path"),
        "page_count": raw_text.get("page_count"),
        "char_count": raw_text.get("char_count"),
        "detected_sections": sections.get("detected_section_names", []),
        "abstract": context.get("abstract", ""),
        "research_context_summary": context.get("context_summary", ""),
        "research_questions": context.get("research_questions", []),
        "methodology": {
            "summary_excerpt": _clip(methodology.get("methodology", ""), 4000),
            "hardware": methodology.get("hardware", []),
            "frameworks": methodology.get("frameworks", []),
            "datasets": methodology.get("datasets", []),
        },
        "results": {
            "summary_excerpt": _clip(results.get("results", ""), 4000),
            "key_metrics": results.get("key_metrics", {}),
        },
        "conclusion": {
            "text_excerpt": _clip(results.get("conclusion", ""), 3000),
            "summary": results.get("conclusion_summary", ""),
        },
    }
    return report


@mcp.tool()
def export_markdown(report: dict[str, Any]) -> str:
    """Convert a structured report into readable Markdown."""
    metrics = report.get("results", {}).get("key_metrics", {})
    metric_lines = metrics.get("metrics", []) if isinstance(metrics, dict) else []
    table_rows = metrics.get("table_like_rows", []) if isinstance(metrics, dict) else []

    lines = [
        "# Research Paper Report",
        "",
        f"- Source: {report.get('source') or 'unknown'}",
        f"- PDF path: {report.get('pdf_path') or 'unknown'}",
        f"- Pages: {report.get('page_count') or 'unknown'}",
        f"- Characters extracted: {report.get('char_count') or 'unknown'}",
        f"- Generated at: {report.get('generated_at')}",
        "",
        "## Detected Sections",
        "",
    ]
    detected_sections = report.get("detected_sections") or []
    lines.extend([f"- {section}" for section in detected_sections] or ["- None detected"])

    lines.extend(
        [
            "",
            "## Abstract",
            "",
            report.get("abstract") or "No abstract extracted.",
            "",
            "## Research Context",
            "",
            report.get("research_context_summary") or "No context summary extracted.",
            "",
            "## Research Questions / Goals",
            "",
        ]
    )
    lines.extend([f"- {item}" for item in report.get("research_questions", [])] or ["- None extracted"])

    methodology = report.get("methodology", {})
    lines.extend(
        [
            "",
            "## Methodology",
            "",
            methodology.get("summary_excerpt") or "No methodology section extracted.",
            "",
            "### Hardware",
            "",
        ]
    )
    lines.extend([f"- {item}" for item in methodology.get("hardware", [])] or ["- None mentioned"])
    lines.extend(["", "### Frameworks / Libraries", ""])
    lines.extend([f"- {item}" for item in methodology.get("frameworks", [])] or ["- None mentioned"])
    lines.extend(["", "### Datasets", ""])
    lines.extend([f"- {item}" for item in methodology.get("datasets", [])] or ["- None mentioned"])

    result_section = report.get("results", {})
    lines.extend(
        [
            "",
            "## Results",
            "",
            result_section.get("summary_excerpt") or "No results section extracted.",
            "",
            "### Key Metrics",
            "",
        ]
    )
    lines.extend([f"- {item}" for item in metric_lines] or ["- None extracted"])
    if table_rows:
        lines.extend(["", "### Table-like Rows", ""])
        lines.extend([f"- `{row}`" for row in table_rows])

    conclusion = report.get("conclusion", {})
    lines.extend(
        [
            "",
            "## Conclusion",
            "",
            conclusion.get("summary") or conclusion.get("text_excerpt") or "No conclusion extracted.",
            "",
        ]
    )
    return "\n".join(lines)


@mcp.tool()
def save_to_file(content: str, filename: str) -> dict[str, Any]:
    """Write content to the output directory and return the saved path."""
    output_dir = Path("output").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename).name
    if not safe_name:
        raise ValueError("filename must include a basename")
    path = output_dir / safe_name
    path.write_text(content, encoding="utf-8")
    return {"path": str(path), "bytes": path.stat().st_size}


if __name__ == "__main__":
    mcp.run(transport="stdio")
