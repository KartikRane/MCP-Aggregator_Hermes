from __future__ import annotations

import argparse
import asyncio
import json

from aggregator.router import ResearchPipelineRouter


async def run() -> None:
    parser = argparse.ArgumentParser(description="Academic paper MCP tree pipeline")
    parser.add_argument("--paper", required=True, help="PDF path, direct PDF URL, or arXiv abs/html URL.")
    parser.add_argument("--manifest", default="config/phase_manifest.json")
    parser.add_argument("--db-path", default="output/step_results.sqlite")
    parser.add_argument("--output-dir", default="output")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--quiet", action="store_true", help="Suppress stage progress logs.")
    parser.add_argument(
        "--verify-gate",
        action="store_true",
        help="Also demonstrate that a Stage 3 tool is blocked during Stage 2.",
    )
    args = parser.parse_args()

    router = ResearchPipelineRouter(
        manifest_path=args.manifest,
        db_path=args.db_path,
        output_dir=args.output_dir,
        verbose=not args.quiet,
    )

    if args.verify_gate:
        message = await router.verify_stage_gate("stage_2_context", "extract_methodology")
        print(f"stage gate verified: {message}")

    result = await router.run_pipeline(args.paper, run_id=args.run_id)
    print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    asyncio.run(run())
