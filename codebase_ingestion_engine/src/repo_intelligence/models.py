from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


NodeType = Literal[
    "repository",
    "file",
    "class",
    "function",
    "method",
    "module",
    "route",
    "cli_command",
    "database",
    "external_resource",
]
EdgeType = Literal[
    "CONTAINS",
    "DEFINES",
    "IMPORTS",
    "CALLS",
    "REFERENCES",
    "ROUTES_TO",
    "READS",
    "WRITES",
    "TESTS",
    "USES",
]


class SourceSpan(BaseModel):
    file_path: str
    line_start: int = 1
    line_end: int = 1


class GraphNode(BaseModel):
    id: str
    type: NodeType
    name: str
    span: Optional[SourceSpan] = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    id: str
    type: EdgeType
    source: str
    target: str
    span: Optional[SourceSpan] = None
    confidence: float = 1.0
    extraction_method: str = "python_ast"
    metadata: dict[str, Any] = Field(default_factory=dict)


class FunctionRecord(BaseModel):
    id: str
    name: str
    qualified_name: str
    kind: Literal["function", "method"]
    file_path: str
    line_start: int
    line_end: int
    parameters: list[str] = Field(default_factory=list)
    decorators: list[str] = Field(default_factory=list)
    docstring: Optional[str] = None
    calls: list[str] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)
    is_entrypoint: bool = False
    code: str = ""


class FileRecord(BaseModel):
    path: str
    language: str = "python"
    size: int = 0
    lines: int = 0
    imports: list[str] = Field(default_factory=list)
    classes: list[str] = Field(default_factory=list)
    functions: list[str] = Field(default_factory=list)


class QualityFinding(BaseModel):
    id: str
    type: Literal["dead_code", "unused_import"]
    severity: Literal["info", "warning", "error"] = "warning"
    title: str
    file_path: str
    line: int
    symbol_id: Optional[str] = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class Hotspot(BaseModel):
    symbol_id: str
    name: str
    file_path: str
    fan_in: int
    fan_out: int
    churn: int = 0
    score: int


class DiagramSet(BaseModel):
    flowchart: str
    architecture: str
    c4: str


class ReviewFinding(BaseModel):
    id: str
    severity: Literal["info", "warning", "error"] = "warning"
    category: Literal["correctness", "security", "performance", "architecture", "tests", "style"] = "correctness"
    title: str
    file_path: str
    line: int
    evidence: dict[str, Any] = Field(default_factory=dict)


class IngestionArtifact(BaseModel):
    manifests: list[dict[str, Any]] = Field(default_factory=list)
    analysis_warnings: list[str] = Field(default_factory=list)
    project_id: str
    repo_path: str
    repo_name: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    files: list[FileRecord]
    functions: list[FunctionRecord]
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    quality_findings: list[QualityFinding]
    hotspots: list[Hotspot]
    architecture_mermaid: str
    diagrams: DiagramSet
