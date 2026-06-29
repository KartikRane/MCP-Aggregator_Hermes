from __future__ import annotations

import re
from typing import Any

from mcp.server.fastmcp import FastMCP


mcp = FastMCP("research-context")


def _sentences(text: str) -> list[str]:
    chunks = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", re.sub(r"\s+", " ", text).strip())
    return [chunk.strip() for chunk in chunks if len(chunk.strip()) > 20]


def _extract_section(text: str, names: list[str], fallback_start: int = 0, fallback_chars: int = 4000) -> str:
    name_pattern = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    start_match = re.search(rf"(?im)^\s*(?:\d+(?:\.\d+)*\.?\s+)?({name_pattern})\s*$", text)
    if not start_match:
        return text[fallback_start : fallback_start + fallback_chars].strip()

    next_heading = re.search(
        r"(?im)^\s*(?:\d+(?:\.\d+)*\.?\s+)?"
        r"(abstract|introduction|background|related work|method|methods|methodology|approach|"
        r"experimental setup|experiments|results|evaluation|discussion|conclusion|references)\s*$",
        text[start_match.end() :],
    )
    end = start_match.end() + next_heading.start() if next_heading else len(text)
    return text[start_match.end() : end].strip()


@mcp.tool()
def extract_abstract(text: str) -> str:
    """Return a cleaned abstract section."""
    abstract = _extract_section(text, ["abstract"], fallback_start=0, fallback_chars=2500)
    abstract = re.sub(r"(?im)^\s*abstract\s*", "", abstract).strip()
    return re.sub(r"\s+", " ", abstract)


@mcp.tool()
def extract_introduction(text: str) -> str:
    """Return the introduction section."""
    intro = _extract_section(text, ["introduction", "intro"], fallback_start=0, fallback_chars=7000)
    return re.sub(r"\n{3,}", "\n\n", intro).strip()


@mcp.tool()
def summarize_context(intro_text: str) -> str:
    """Produce a concise 3-5 sentence research context summary."""
    selected = _sentences(intro_text)[:5]
    if not selected:
        return intro_text[:900].strip()
    return " ".join(selected[:5])


@mcp.tool()
def extract_research_questions(intro_text: str) -> list[str]:
    """Extract likely research goals, questions, and contributions from the introduction."""
    keywords = re.compile(
        r"\b(we|this paper|our work|our goal|aim|objective|question|investigate|study|"
        r"propose|introduce|contribute|address|seek|demonstrate)\b",
        re.IGNORECASE,
    )
    questions: list[str] = []
    for sentence in _sentences(intro_text):
        if "?" in sentence or keywords.search(sentence):
            cleaned = re.sub(r"\s+", " ", sentence).strip()
            if cleaned not in questions:
                questions.append(cleaned)
        if len(questions) >= 8:
            break

    if not questions:
        questions = _sentences(intro_text)[:4]
    return questions


if __name__ == "__main__":
    mcp.run(transport="stdio")
