from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from db.step_results import StepResultsDB


class ToolAccessError(RuntimeError):
    """Raised when a tool is called outside its active manifest phase."""


class ManifestError(RuntimeError):
    """Raised when an MCP server does not match the phase manifest."""


@dataclass(frozen=True)
class Phase:
    id: str
    name: str
    command: str
    args: list[str]
    tools: list[str]


class ActiveStageClient:
    """MCP client wrapper for exactly one active stage."""

    def __init__(self, phase: Phase, session: ClientSession, available_tools: list[str]) -> None:
        self.phase = phase
        self.session = session
        self.available_tools = available_tools

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        if name not in self.phase.tools:
            allowed = ", ".join(self.phase.tools)
            raise ToolAccessError(
                f"Tool '{name}' is not active in phase '{self.phase.id}'. "
                f"Allowed tools for this phase: {allowed}"
            )
        if name not in self.available_tools:
            raise ToolAccessError(
                f"Tool '{name}' is listed in the manifest but not exposed by server '{self.phase.name}'."
            )

        result = await self.session.call_tool(name, arguments or {})
        if getattr(result, "isError", False):
            raise RuntimeError(self._result_text(result) or f"MCP tool failed: {name}")
        return self._parse_tool_result(result)

    @staticmethod
    def _result_text(result: Any) -> str:
        chunks = []
        for content in getattr(result, "content", []) or []:
            text = getattr(content, "text", None)
            if text:
                chunks.append(text)
        return "\n".join(chunks).strip()

    @classmethod
    def _parse_tool_result(cls, result: Any) -> Any:
        structured = getattr(result, "structuredContent", None)
        if structured is None:
            structured = getattr(result, "structured_content", None)
        if structured is None and hasattr(result, "model_dump"):
            dumped = result.model_dump(by_alias=True)
            structured = dumped.get("structuredContent") or dumped.get("structured_content")

        if structured is not None:
            if isinstance(structured, dict) and set(structured.keys()) == {"result"}:
                return structured["result"]
            return structured

        text = cls._result_text(result)
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text


class ResearchPipelineRouter:
    """Central MCP aggregator that loads one stage server at a time."""

    def __init__(
        self,
        manifest_path: str | Path = "config/phase_manifest.json",
        db_path: str | Path = "output/step_results.sqlite",
        output_dir: str | Path = "output",
        verbose: bool = True,
    ) -> None:
        self.project_root = Path(__file__).resolve().parents[1]
        self.manifest_path = self._resolve_path(manifest_path)
        self.output_dir = self._resolve_path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.db = StepResultsDB(self._resolve_path(db_path))
        self.verbose = verbose
        self.phases = self._load_manifest(self.manifest_path)

    def _resolve_path(self, path: str | Path) -> Path:
        path = Path(path)
        if path.is_absolute():
            return path
        return self.project_root / path

    def _load_manifest(self, manifest_path: Path) -> list[Phase]:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        phases = []
        for item in data["stages"]:
            server = item["server"]
            phases.append(
                Phase(
                    id=item["id"],
                    name=item["name"],
                    command=server["command"],
                    args=list(server.get("args", [])),
                    tools=list(item["tools"]),
                )
            )
        return phases

    def _server_parameters(self, phase: Phase) -> StdioServerParameters:
        command = sys.executable if phase.command == "{python}" else phase.command
        args = []
        for arg in phase.args:
            if arg.endswith(".py") and not Path(arg).is_absolute():
                args.append(str(self.project_root / arg))
            else:
                args.append(arg)

        env = dict(os.environ)
        existing_pythonpath = env.get("PYTHONPATH")
        env["PYTHONPATH"] = (
            str(self.project_root)
            if not existing_pythonpath
            else f"{self.project_root}{os.pathsep}{existing_pythonpath}"
        )
        return StdioServerParameters(command=command, args=args, env=env, cwd=str(self.project_root))

    @asynccontextmanager
    async def active_stage(self, phase: Phase) -> AsyncIterator[ActiveStageClient]:
        """Load a single MCP server and unload it when the phase exits."""
        params = self._server_parameters(phase)
        async with AsyncExitStack() as stack:
            read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            listed = await session.list_tools()
            available = sorted(tool.name for tool in listed.tools)
            expected = sorted(phase.tools)
            if available != expected:
                raise ManifestError(
                    f"Manifest/server mismatch for {phase.id}. "
                    f"Expected tools {expected}, server exposed {available}."
                )
            self._log(f"[{phase.id}] active tools: {', '.join(available)}")
            yield ActiveStageClient(phase=phase, session=session, available_tools=available)
        self._log(f"[{phase.id}] tools unloaded")

    def _log(self, message: str) -> None:
        if self.verbose:
            print(message, flush=True)

    def _phase(self, stage_id: str) -> Phase:
        for phase in self.phases:
            if phase.id == stage_id:
                return phase
        raise KeyError(stage_id)

    async def run_pipeline(self, paper: str, run_id: str | None = None) -> dict[str, Any]:
        run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self._log(f"run_id: {run_id}")

        ingestion = await self._run_ingestion(run_id, paper)
        text = ingestion["raw_text"]["text"]

        context = await self._run_context(run_id, text)
        methodology = await self._run_methodology(run_id, text)
        results = await self._run_results(run_id, text)
        report_outputs = await self._run_report(
            run_id,
            {
                "stage_1_ingestion": ingestion,
                "stage_2_context": context,
                "stage_3_methodology": methodology,
                "stage_4_results": results,
            },
        )

        return {
            "run_id": run_id,
            "outputs": report_outputs,
            "step_results_db": str(self.db.db_path),
            "orchestrator_context": self.db.list_summaries(run_id),
        }

    async def _run_ingestion(self, run_id: str, paper: str) -> dict[str, Any]:
        phase = self._phase("stage_1_ingestion")
        async with self.active_stage(phase) as stage:
            output_dir = str(self.output_dir / "papers")
            fetch = await stage.call_tool("fetch_paper", {"url": paper, "output_dir": output_dir})
            raw_text = await stage.call_tool("extract_raw_text", {"pdf_path": fetch["pdf_path"]})
            sections = await stage.call_tool("detect_sections", {"text": raw_text["text"]})

        result = {"fetch": fetch, "raw_text": raw_text, "sections": sections}
        self.db.save_result(run_id, phase.id, phase.name, result, self._compress_stage(phase.id, result))
        return result

    async def _run_context(self, run_id: str, text: str) -> dict[str, Any]:
        phase = self._phase("stage_2_context")
        previous_summaries = self.db.list_summaries(run_id)
        async with self.active_stage(phase) as stage:
            abstract = await stage.call_tool("extract_abstract", {"text": text})
            intro = await stage.call_tool("extract_introduction", {"text": text})
            context_summary = await stage.call_tool("summarize_context", {"intro_text": intro})
            research_questions = await stage.call_tool("extract_research_questions", {"intro_text": intro})

        result = {
            "abstract": abstract,
            "introduction": intro,
            "context_summary": context_summary,
            "research_questions": research_questions,
            "orchestrator_received": previous_summaries,
        }
        self.db.save_result(run_id, phase.id, phase.name, result, self._compress_stage(phase.id, result))
        return result

    async def _run_methodology(self, run_id: str, text: str) -> dict[str, Any]:
        phase = self._phase("stage_3_methodology")
        previous_summaries = self.db.list_summaries(run_id)
        async with self.active_stage(phase) as stage:
            methodology = await stage.call_tool("extract_methodology", {"text": text})
            hardware = await stage.call_tool("identify_hardware", {"text": text})
            frameworks = await stage.call_tool("identify_frameworks", {"text": text})
            datasets = await stage.call_tool("extract_datasets", {"text": text})

        result = {
            "methodology": methodology,
            "hardware": hardware,
            "frameworks": frameworks,
            "datasets": datasets,
            "orchestrator_received": previous_summaries,
        }
        self.db.save_result(run_id, phase.id, phase.name, result, self._compress_stage(phase.id, result))
        return result

    async def _run_results(self, run_id: str, text: str) -> dict[str, Any]:
        phase = self._phase("stage_4_results")
        previous_summaries = self.db.list_summaries(run_id)
        async with self.active_stage(phase) as stage:
            results = await stage.call_tool("extract_results", {"text": text})
            conclusion = await stage.call_tool("extract_conclusion", {"text": text})
            conclusion_summary = await stage.call_tool(
                "summarize_conclusion",
                {"conclusion_text": conclusion},
            )
            key_metrics = await stage.call_tool("extract_key_metrics", {"results_text": results})

        result = {
            "results": results,
            "conclusion": conclusion,
            "conclusion_summary": conclusion_summary,
            "key_metrics": key_metrics,
            "orchestrator_received": previous_summaries,
        }
        self.db.save_result(run_id, phase.id, phase.name, result, self._compress_stage(phase.id, result))
        return result

    async def _run_report(self, run_id: str, all_stage_outputs: dict[str, Any]) -> dict[str, Any]:
        phase = self._phase("stage_5_report")
        previous_summaries = self.db.list_summaries(run_id)
        async with self.active_stage(phase) as stage:
            report = await stage.call_tool("compile_report", {"all_stage_outputs": all_stage_outputs})
            markdown = await stage.call_tool("export_markdown", {"report": report})
            json_file = await stage.call_tool(
                "save_to_file",
                {
                    "content": json.dumps(report, indent=2, ensure_ascii=True),
                    "filename": f"report_{run_id}.json",
                },
            )
            markdown_file = await stage.call_tool(
                "save_to_file",
                {"content": markdown, "filename": f"report_{run_id}.md"},
            )

        result = {
            "report": report,
            "markdown": markdown,
            "json_file": json_file,
            "markdown_file": markdown_file,
            "orchestrator_received": previous_summaries,
        }
        self.db.save_result(run_id, phase.id, phase.name, result, self._compress_stage(phase.id, result))
        return result

    def _compress_stage(self, stage_id: str, result: dict[str, Any]) -> dict[str, Any]:
        if stage_id == "stage_1_ingestion":
            raw_text = result.get("raw_text", {})
            sections = result.get("sections", {})
            return {
                "pdf_path": result.get("fetch", {}).get("pdf_path"),
                "page_count": raw_text.get("page_count"),
                "char_count": raw_text.get("char_count"),
                "detected_sections": sections.get("detected_section_names", []),
                "text_preview": self._clip(raw_text.get("text", ""), 900),
            }
        if stage_id == "stage_2_context":
            return {
                "abstract_preview": self._clip(result.get("abstract", ""), 900),
                "context_summary": result.get("context_summary", ""),
                "research_questions": result.get("research_questions", [])[:8],
            }
        if stage_id == "stage_3_methodology":
            return {
                "methodology_preview": self._clip(result.get("methodology", ""), 900),
                "hardware": result.get("hardware", [])[:12],
                "frameworks": result.get("frameworks", [])[:20],
                "datasets": result.get("datasets", [])[:12],
            }
        if stage_id == "stage_4_results":
            metrics = result.get("key_metrics", {})
            return {
                "results_preview": self._clip(result.get("results", ""), 900),
                "conclusion_summary": result.get("conclusion_summary", ""),
                "key_metrics": metrics.get("metrics", [])[:12] if isinstance(metrics, dict) else [],
            }
        if stage_id == "stage_5_report":
            return {
                "json_file": result.get("json_file", {}).get("path"),
                "markdown_file": result.get("markdown_file", {}).get("path"),
            }
        return {"preview": self._clip(json.dumps(result, ensure_ascii=True), 900)}

    @staticmethod
    def _clip(value: str, limit: int) -> str:
        value = value or ""
        if len(value) <= limit:
            return value
        return value[:limit].rstrip() + "..."

    async def verify_stage_gate(self, stage_id: str, forbidden_tool: str) -> str:
        """Utility used by tests/demos to prove cross-stage calls are blocked."""
        phase = self._phase(stage_id)
        async with self.active_stage(phase) as stage:
            try:
                await stage.call_tool(forbidden_tool, {})
            except ToolAccessError as exc:
                return str(exc)
        raise AssertionError(f"Forbidden tool '{forbidden_tool}' was unexpectedly callable.")


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Run the MCP research paper pipeline.")
    parser.add_argument("--paper", required=True, help="PDF path, direct PDF URL, or arXiv abs/html URL.")
    parser.add_argument("--manifest", default="config/phase_manifest.json")
    parser.add_argument("--db-path", default="output/step_results.sqlite")
    parser.add_argument("--output-dir", default="output")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    router = ResearchPipelineRouter(
        manifest_path=args.manifest,
        db_path=args.db_path,
        output_dir=args.output_dir,
        verbose=not args.quiet,
    )
    result = await router.run_pipeline(args.paper, run_id=args.run_id)
    print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    asyncio.run(_main())
