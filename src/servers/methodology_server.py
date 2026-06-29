from __future__ import annotations

import re

from mcp.server.fastmcp import FastMCP


mcp = FastMCP("research-methodology")


def _extract_section(text: str, names: list[str], fallback_regex: str | None = None) -> str:
    name_pattern = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    start_match = re.search(rf"(?im)^\s*(?:\d+(?:\.\d+)*\.?\s+)?({name_pattern})\s*$", text)
    if not start_match and fallback_regex:
        start_match = re.search(fallback_regex, text, flags=re.IGNORECASE | re.MULTILINE)
    if not start_match:
        return ""

    next_heading = re.search(
        r"(?im)^\s*(?:\d+(?:\.\d+)*\.?\s+)?"
        r"(abstract|introduction|background|related work|method|methods|methodology|approach|model|"
        r"implementation details|experimental setup|experiments|results|evaluation|analysis|"
        r"discussion|conclusion|references)\s*$",
        text[start_match.end() :],
    )
    end = start_match.end() + next_heading.start() if next_heading else len(text)
    return text[start_match.end() : end].strip()


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        normalized = re.sub(r"\s+", " ", item).strip(" .,;:")
        key = normalized.lower()
        if normalized and key not in seen:
            seen.add(key)
            out.append(normalized)
    return out


@mcp.tool()
def extract_methodology(text: str) -> str:
    """Return methods, approach, experiments, or implementation sections."""
    chunks = []
    for names in [
        ["method", "methods", "methodology", "approach", "model"],
        ["experimental setup", "implementation details", "experiments"],
    ]:
        section = _extract_section(text, names)
        if section and section not in chunks:
            chunks.append(section)
    return "\n\n".join(chunks).strip()


@mcp.tool()
def identify_hardware(text: str) -> list[str]:
    """List GPUs, CPUs, TPUs, and compute clusters mentioned in the paper."""
    patterns = [
        r"\b(?:NVIDIA\s+)?(?:A100|H100|V100|P100|T4|K80|RTX\s?\d{3,4}|GTX\s?\d{3,4})\b",
        r"\b(?:GPU|GPUs|TPU|TPUs|CPU|CPUs)\b[^.\n;]{0,80}",
        r"\b\d+\s*(?:x\s*)?(?:GPU|GPUs|TPU|TPUs|CPU|CPUs|nodes|cores)\b[^.\n;]{0,80}",
        r"\b(?:cluster|supercomputer|DGX|TPU Pod|Slurm|Kubernetes)\b[^.\n;]{0,100}",
    ]
    matches: list[str] = []
    for pattern in patterns:
        matches.extend(re.findall(pattern, text, flags=re.IGNORECASE))
    return _unique([match if isinstance(match, str) else " ".join(match) for match in matches])[:25]


@mcp.tool()
def identify_frameworks(text: str) -> list[str]:
    """List ML frameworks, libraries, and tooling mentioned in the paper."""
    frameworks = [
        "PyTorch",
        "TensorFlow",
        "JAX",
        "Keras",
        "scikit-learn",
        "sklearn",
        "Hugging Face",
        "Transformers",
        "DeepSpeed",
        "Megatron",
        "Fairseq",
        "CUDA",
        "cuDNN",
        "NCCL",
        "Ray",
        "Spark",
        "NumPy",
        "SciPy",
        "Pandas",
        "XGBoost",
        "LightGBM",
        "OpenAI Gym",
        "Gymnasium",
    ]
    found = []
    for name in frameworks:
        if re.search(rf"\b{re.escape(name)}\b", text, flags=re.IGNORECASE):
            found.append(name)
    return _unique(found)


@mcp.tool()
def extract_datasets(text: str) -> list[str]:
    """List datasets used by the paper, including size hints when nearby text mentions them."""
    known = [
        "ImageNet",
        "CIFAR-10",
        "CIFAR-100",
        "MNIST",
        "COCO",
        "SQuAD",
        "GLUE",
        "SuperGLUE",
        "WMT",
        "WikiText",
        "Common Crawl",
        "C4",
        "LAION",
        "The Pile",
        "PubMed",
        "MIMIC",
        "LibriSpeech",
        "OpenWebText",
        "BooksCorpus",
    ]
    candidates = []
    for name in known:
        for match in re.finditer(rf"\b{re.escape(name)}\b", text, flags=re.IGNORECASE):
            start = max(0, match.start() - 80)
            end = min(len(text), match.end() + 120)
            candidates.append(text[start:end])

    generic = re.findall(
        r"\b(?:dataset|corpus|benchmark)\s+(?:called|named)?\s*([A-Z][A-Za-z0-9_-]{2,}(?:\s+[A-Z][A-Za-z0-9_-]{2,}){0,3})",
        text,
    )
    candidates.extend(generic)

    size_pattern = re.compile(r"\b\d+(?:\.\d+)?\s*(?:k|K|M|B|million|billion|thousand)?\s*(?:samples|examples|images|tokens|documents|sentences|pairs)\b")
    normalized = []
    for candidate in candidates:
        compact = re.sub(r"\s+", " ", candidate).strip()
        sizes = size_pattern.findall(compact)
        if sizes:
            normalized.append(f"{compact} (size hints: {', '.join(_unique(sizes))})")
        else:
            normalized.append(compact)
    return _unique(normalized)[:25]


if __name__ == "__main__":
    mcp.run(transport="stdio")
