from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from mcp.server.fastmcp import FastMCP
from pypdf import PdfReader


mcp = FastMCP("research-ingestion")

SECTION_ALIASES = {
    "abstract": ["abstract"],
    "introduction": ["introduction", "intro"],
    "background": ["background", "related work", "preliminaries"],
    "methodology": [
        "method",
        "methods",
        "methodology",
        "approach",
        "model",
        "experimental setup",
        "implementation details",
        "experiments",
    ],
    "results": ["results", "evaluation", "experiments and results", "analysis"],
    "discussion": ["discussion"],
    "conclusion": ["conclusion", "conclusions", "limitations", "future work"],
}


def _is_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"}


def _arxiv_pdf_url(url: str) -> str | None:
    match = re.search(r"arxiv\.org/(abs|html)/([^?#]+)", url)
    if not match:
        return None
    paper_id = match.group(2).replace(".pdf", "")
    return f"https://arxiv.org/pdf/{paper_id}.pdf"


def _safe_filename(url: str) -> str:
    parsed = urlparse(url)
    raw = Path(parsed.path).name or "paper.pdf"
    if not raw.endswith(".pdf"):
        raw = f"{raw}.pdf"
    return re.sub(r"[^A-Za-z0-9._-]+", "_", raw)


def _download_pdf(url: str, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf_url = _arxiv_pdf_url(url) or url
    headers = {"User-Agent": "mcp-research-pipeline/0.1"}
    response = requests.get(pdf_url, headers=headers, timeout=45)
    response.raise_for_status()

    content_type = response.headers.get("content-type", "").lower()
    if "pdf" not in content_type and not response.content.startswith(b"%PDF"):
        raise ValueError(f"URL did not return a PDF: {pdf_url}")

    path = output_dir / _safe_filename(pdf_url)
    path.write_bytes(response.content)
    return path


def _clean_text(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _heading_pattern() -> re.Pattern[str]:
    headings = sorted({name for names in SECTION_ALIASES.values() for name in names}, key=len, reverse=True)
    joined = "|".join(re.escape(item) for item in headings)
    return re.compile(
        rf"(?im)^\s*(?:\d+(?:\.\d+)*\.?\s+)?({joined})\s*$",
    )


def _canonical_heading(heading: str) -> str:
    normalized = heading.strip().lower()
    for canonical, aliases in SECTION_ALIASES.items():
        if normalized in aliases:
            return canonical
    return normalized


@mcp.tool()
def fetch_paper(url: str, output_dir: str = "output/papers") -> dict[str, Any]:
    """Download a PDF from a URL, convert arXiv abstract URLs to PDFs, or accept a local PDF path."""
    source = url.strip()
    if not source:
        raise ValueError("url must not be empty")

    if _is_url(source):
        pdf_path = _download_pdf(source, Path(output_dir))
        return {
            "source": source,
            "resolved_source": str(pdf_path),
            "pdf_path": str(pdf_path),
            "bytes": pdf_path.stat().st_size,
            "downloaded": True,
        }

    pdf_path = Path(source).expanduser().resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(f"Paper path does not exist: {pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        raise ValueError(f"Expected a PDF file, got: {pdf_path}")
    return {
        "source": source,
        "resolved_source": str(pdf_path),
        "pdf_path": str(pdf_path),
        "bytes": pdf_path.stat().st_size,
        "downloaded": False,
    }


@mcp.tool()
def extract_raw_text(pdf_path: str) -> dict[str, Any]:
    """Extract full text from a PDF file."""
    path = Path(pdf_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"PDF does not exist: {path}")

    reader = PdfReader(str(path))
    pages: list[str] = []
    for index, page in enumerate(reader.pages, start=1):
        page_text = page.extract_text() or ""
        pages.append(f"\n\n[Page {index}]\n{page_text}")
    text = _clean_text("\n".join(pages))
    return {
        "pdf_path": str(path),
        "page_count": len(reader.pages),
        "char_count": len(text),
        "text": text,
    }


@mcp.tool()
def detect_sections(text: str) -> dict[str, Any]:
    """Identify common academic section boundaries in extracted paper text."""
    matches = list(_heading_pattern().finditer(text))
    boundaries: list[dict[str, Any]] = []
    sections: dict[str, str] = {}

    for index, match in enumerate(matches):
        canonical = _canonical_heading(match.group(1))
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        content = text[start:end].strip()
        if not content:
            continue
        if canonical not in sections:
            sections[canonical] = content
            boundaries.append(
                {
                    "section": canonical,
                    "heading": match.group(1),
                    "start": start,
                    "end": end,
                    "char_count": len(content),
                }
            )

    return {
        "sections": sections,
        "boundaries": boundaries,
        "detected_section_names": list(sections.keys()),
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
