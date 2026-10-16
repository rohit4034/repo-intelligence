from __future__ import annotations

import hashlib
import re
from collections import deque

from .models import FunctionRecord, GraphEdge, IngestionArtifact, ReviewFinding


IMPACT_EDGE_TYPES = {"CALLS", "REFERENCES", "TESTS", "ROUTES_TO"}
FLOW_EDGE_TYPES = {"CALLS", "ROUTES_TO", "READS", "WRITES", "USES"}


def graph_payload(artifact: IngestionArtifact) -> dict:
    return {
        "nodes": [node.model_dump(mode="json") for node in artifact.nodes],
        "edges": [edge.model_dump(mode="json") for edge in artifact.edges],
    }


def impact_analysis(artifact: IngestionArtifact, symbol_id: str) -> dict:
    reverse: dict[str, list[GraphEdge]] = {}
    forward: dict[str, list[GraphEdge]] = {}
    for edge in artifact.edges:
        if edge.type in IMPACT_EDGE_TYPES:
            reverse.setdefault(edge.target, []).append(edge)
            forward.setdefault(edge.source, []).append(edge)

    impacted: list[dict] = []
    queue: deque[tuple[str, int]] = deque([(symbol_id, 0)])
    seen = {symbol_id}
    while queue:
        current, depth = queue.popleft()
        if depth >= 4:
            continue
        for edge in reverse.get(current, []):
            if edge.source in seen:
                continue
            seen.add(edge.source)
            impacted.append(
                {
                    "symbol_id": edge.source,
                    "via": edge.target,
                    "edge_type": edge.type,
                    "confidence": edge.confidence,
                    "depth": depth + 1,
                    "evidence": edge.span.model_dump(mode="json") if edge.span else None,
                }
            )
            queue.append((edge.source, depth + 1))

    return {
        "target": symbol_id,
        "direct_dependencies": [
            {"symbol_id": edge.target, "edge_type": edge.type, "evidence": edge.span.model_dump(mode="json") if edge.span else None}
            for edge in forward.get(symbol_id, [])
        ],
        "impacted_callers": impacted,
    }


def flow_explanation(artifact: IngestionArtifact, entrypoint_id: str) -> dict:
    functions_by_id = {fn.id: fn for fn in artifact.functions}
    calls: dict[str, list[str]] = {}
    for edge in artifact.edges:
        if edge.type in FLOW_EDGE_TYPES:
            calls.setdefault(edge.source, []).append(edge.target)

    paths: list[list[str]] = []
    queue: deque[list[str]] = deque([[entrypoint_id]])
    while queue and len(paths) < 20:
        path = queue.popleft()
        next_nodes = calls.get(path[-1], [])
        if not next_nodes or len(path) >= 8:
            paths.append(path)
            continue
        for next_node in next_nodes:
            if next_node not in path:
                queue.append(path + [next_node])

    return {
        "entrypoint": entrypoint_id,
        "paths": [
            [
                {
                    "symbol_id": symbol_id,
                    "name": functions_by_id.get(symbol_id).qualified_name if symbol_id in functions_by_id else symbol_id,
                    "file_path": functions_by_id.get(symbol_id).file_path if symbol_id in functions_by_id else None,
                }
                for symbol_id in path
            ]
            for path in paths
        ],
    }


def function_documentation(artifact: IngestionArtifact, symbol_id: str) -> dict:
    functions_by_id: dict[str, FunctionRecord] = {fn.id: fn for fn in artifact.functions}
    fn = functions_by_id.get(symbol_id)
    if not fn:
        raise KeyError(symbol_id)
    incoming = [edge.source for edge in artifact.edges if edge.type == "CALLS" and edge.target == symbol_id]
    outgoing = [edge.target for edge in artifact.edges if edge.type == "CALLS" and edge.source == symbol_id]
    references = [edge.source for edge in artifact.edges if edge.type == "REFERENCES" and edge.target == symbol_id]
    routes = [edge.source for edge in artifact.edges if edge.type == "ROUTES_TO" and edge.target == symbol_id]
    io_edges = [
        edge.model_dump(mode="json")
        for edge in artifact.edges
        if edge.source == symbol_id and edge.type in {"READS", "WRITES", "USES"}
    ]
    return {
        "symbol_id": fn.id,
        "name": fn.qualified_name,
        "file_path": fn.file_path,
        "lines": [fn.line_start, fn.line_end],
        "summary": fn.docstring or f"{fn.qualified_name} is a {fn.kind} extracted from {fn.file_path}.",
        "parameters": fn.parameters,
        "decorators": fn.decorators,
        "calls": outgoing,
        "called_by": incoming,
        "referenced_by": references,
        "routes": routes,
        "io": io_edges,
        "evidence": {"file_path": fn.file_path, "line_start": fn.line_start, "line_end": fn.line_end},
    }


def diagram_payload(artifact: IngestionArtifact, kind: str = "flowchart") -> dict:
    diagrams = artifact.diagrams.model_dump(mode="json")
    return {"kind": kind, "mermaid": diagrams.get(kind, artifact.architecture_mermaid)}


def review_diff(artifact: IngestionArtifact, diff: str) -> dict:
    touched_files = _touched_files(diff)
    findings: list[ReviewFinding] = []
    functions_by_file: dict[str, list[FunctionRecord]] = {}
    for fn in artifact.functions:
        functions_by_file.setdefault(fn.file_path, []).append(fn)

    for file_path in touched_files:
        related_symbols = [fn.id for fn in functions_by_file.get(file_path, [])]
        file_findings = [finding for finding in artifact.quality_findings if finding.file_path == file_path]
        for finding in file_findings[:8]:
            findings.append(
                ReviewFinding(
                    id=_stable_id(f"quality:{finding.id}"),
                    severity=finding.severity if finding.severity in {"info", "warning", "error"} else "warning",
                    category="correctness",
                    title=f"Existing analyzer finding in changed file: {finding.title}",
                    file_path=file_path,
                    line=finding.line,
                    evidence={"source": "quality", "finding": finding.model_dump(mode="json")},
                )
            )
        if not file_findings and related_symbols:
            findings.append(
                ReviewFinding(
                    id=_stable_id(f"context:{file_path}"),
                    severity="info",
                    category="architecture",
                    title=f"{file_path} touches {len(related_symbols)} indexed symbols",
                    file_path=file_path,
                    line=1,
                    evidence={"symbols": related_symbols[:12]},
                )
            )

    impacted = []
    for file_path in touched_files:
        for fn in functions_by_file.get(file_path, [])[:8]:
            impacted.append(impact_analysis(artifact, fn.id))

    return {
        "summary": (
            f"Reviewed {len(touched_files)} changed files against graph, quality findings, and impact traversal. "
            "LLM review can be layered on top of this evidence bundle."
        ),
        "touched_files": touched_files,
        "findings": [finding.model_dump(mode="json") for finding in findings],
        "impact": impacted[:8],
        "evidence_gate": {
            "requires_file_path": True,
            "requires_line": True,
            "requires_existing_graph_or_static_finding": True,
        },
    }


def answer_question(artifact: IngestionArtifact, message: str) -> dict:
    text = message.lower()
    if "dead" in text or "unused" in text or "quality" in text:
        return {
            "answer": f"I found {len(artifact.quality_findings)} quality findings.",
            "evidence": [finding.model_dump(mode="json") for finding in artifact.quality_findings[:8]],
        }
    if "hotspot" in text or "complex" in text:
        return {
            "answer": f"The top hotspot is {artifact.hotspots[0].name if artifact.hotspots else 'not available yet'}.",
            "evidence": [hotspot.model_dump(mode="json") for hotspot in artifact.hotspots[:8]],
        }
    if "impact" in text:
        return {
            "answer": "Impact analysis follows reverse CALLS, REFERENCES, TESTS, and ROUTES_TO edges.",
            "evidence": [{"edge_types": sorted(IMPACT_EDGE_TYPES)}],
        }
    if "flow" in text:
        return {
            "answer": "Flow tracing follows entrypoint, call, IO, and external-resource edges.",
            "evidence": [{"edge_types": sorted(FLOW_EDGE_TYPES)}],
        }
    if "architecture" in text or "diagram" in text:
        return {
            "answer": "The architecture views include flowchart, Mermaid architecture-beta, and C4 container variants.",
            "evidence": [{"type": "mermaid", "content": artifact.diagrams.model_dump(mode="json")}],
        }

    return {
        "answer": (
            f"{artifact.repo_name} has {len(artifact.files)} Python files, "
            f"{len(artifact.functions)} functions/methods, and {len(artifact.edges)} graph edges. "
            "Ask about impact, architecture, hotspots, dead code, unused imports, or a specific function."
        ),
        "evidence": [
            {
                "files": len(artifact.files),
                "functions": len(artifact.functions),
                "nodes": len(artifact.nodes),
                "edges": len(artifact.edges),
            }
        ],
    }


def _touched_files(diff: str) -> list[str]:
    files: list[str] = []
    for line in diff.splitlines():
        match = re.match(r"^\+\+\+ b/(.+)$", line)
        if match:
            files.append(match.group(1))
            continue
        match = re.match(r"^diff --git a/.+ b/(.+)$", line)
        if match:
            files.append(match.group(1))
    return sorted(set(files))


def _stable_id(value: str) -> str:
    return hashlib.sha1(value.encode()).hexdigest()[:16]
