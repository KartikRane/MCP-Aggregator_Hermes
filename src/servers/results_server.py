from __future__ import annotations

import re
from typing import Any

from mcp.server.fastmcp import FastMCP


mcp = FastMCP("research-results")


def _sentences(text: str) -> list[str]:
    chunks = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", re.sub(r"\s+", " ", text).strip())
    return [chunk.strip() for chunk in chunks if len(chunk.strip()) > 20]


def _extract_section(text: str, names: list[str]) -> str:
    name_pattern = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    start_match = re.search(rf"(?im)^\s*(?:\d+(?:\.\d+)*\.?\s+)?({name_pattern})\s*$", text)
    if not start_match:
        return ""

    next_heading = re.search(
        r"(?im)^\s*(?:\d+(?:\.\d+)*\.?\s+)?"
        r"(abstract|introduction|background|related work|method|methods|methodology|approach|"
        r"experiments|results|evaluation|analysis|discussion|conclusion|references|appendix)\s*$",
        text[start_match.end() :],
    )
    end = start_match.end() + next_heading.start() if next_heading else len(text)
    return text[start_match.end() : end].strip()


@mcp.tool()
def extract_results(text: str) -> str:
    """Return results, evaluation, analysis, or experiments sections."""
    chunks = []
    for names in [["results", "evaluation", "analysis"], ["experiments"]]:
        section = _extract_section(text, names)
        if section and section not in chunks:
            chunks.append(section)
    return "\n\n".join(chunks).strip()


@mcp.tool()
def extract_conclusion(text: str) -> str:
    """Return conclusion, limitations, or future work sections."""
    chunks = []
    for names in [["conclusion", "conclusions"], ["limitations", "future work"]]:
        section = _extract_section(text, names)
        if section and section not in chunks:
            chunks.append(section)
    return "\n\n".join(chunks).strip()


@mcp.tool()
def summarize_conclusion(conclusion_text: str) -> str:
    """Produce a concise 3-5 sentence conclusion summary."""
    selected = _sentences(conclusion_text)[:5]
    if not selected:
        return conclusion_text[:900].strip()
    return " ".join(selected[:5])


@mcp.tool()
def extract_key_metrics(results_text: str) -> dict[str, Any]:
    """Extract reported numeric metrics and table-like rows from results text."""
    metric_terms = (
        "accuracy|acc\\.?|f1|precision|recall|auc|auroc|bleu|rouge|meteor|perplexity|ppl|"
        "loss|error|wer|cer|map|mrr|ndcg|pass@\\d+|latency|throughput|speedup|params|flops"
    )
    number = r"[-+]?\d+(?:\.\d+)?\s*(?:%|x|ms|s|GB|MB|B|M|K)?"
    metric_pattern = re.compile(
        rf"(?i)\b(?:{metric_terms})\b[^.\n;:]{{0,80}}{number}|{number}[^.\n;:]{{0,80}}\b(?:{metric_terms})\b"
    )
    metrics = []
    for match in metric_pattern.finditer(results_text):
        metrics.append(re.sub(r"\s+", " ", match.group(0)).strip())

    table_rows = []
    for line in results_text.splitlines():
        compact = re.sub(r"\s+", " ", line).strip()
        if len(compact) < 20:
            continue
        numeric_count = len(re.findall(number, compact))
        if numeric_count >= 3:
            table_rows.append(compact)

    seen = set()
    unique_metrics = []
    for item in metrics:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            unique_metrics.append(item)

    return {
        "metrics": unique_metrics[:40],
        "table_like_rows": table_rows[:25],
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
