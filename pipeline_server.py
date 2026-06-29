from __future__ import annotations

from typing import Any

from aggregator.router import ResearchPipelineRouter
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("research-pipeline", host="0.0.0.0", port=8000)


@mcp.tool()
async def run_research_pipeline(paper: str, verify_gate: bool = False) -> dict[str, Any]:
    """Run the full stage-gated research pipeline for an arXiv URL, PDF URL, or local PDF path."""
    router = ResearchPipelineRouter(
        manifest_path="config/phase_manifest.json",
        db_path="output/step_results.sqlite",
        output_dir="output",
        verbose=False,
    )

    result = await router.run_pipeline(paper)

    if verify_gate:
        result["stage_gate_verification"] = await router.verify_stage_gate(
            "stage_2_context",
            "extract_methodology",
        )

    return result


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
