from pathlib import Path

from repo_intelligence.analyzer import RepositoryAnalyzer
from repo_intelligence.capabilities import diagram_payload, impact_analysis, review_diff


def test_analyzer_builds_calls_and_quality_findings(tmp_path: Path) -> None:
    repo = tmp_path / "sample"
    repo.mkdir()
    (repo / "app.py").write_text(
        """
import os
import json

def main():
    return helper()

def helper():
    return 1

def unused():
    return json.dumps({})
""".strip(),
        encoding="utf-8",
    )

    artifact = RepositoryAnalyzer().analyze(repo, project_id="sample")

    call_edges = [edge for edge in artifact.edges if edge.type == "CALLS"]
    assert len(artifact.files) == 1
    assert any(edge.source.endswith(":main") and edge.target.endswith(":helper") for edge in call_edges)
    assert any(finding.type == "unused_import" and "os" in finding.title for finding in artifact.quality_findings)
    assert any(hotspot.name == "helper" for hotspot in artifact.hotspots)
    assert artifact.diagrams.flowchart.startswith("flowchart")


def test_impact_analysis_returns_reverse_callers(tmp_path: Path) -> None:
    repo = tmp_path / "sample"
    repo.mkdir()
    (repo / "app.py").write_text(
        """
def endpoint():
    return service()

def service():
    return repository()

def repository():
    return 42
""".strip(),
        encoding="utf-8",
    )
    artifact = RepositoryAnalyzer().analyze(repo, project_id="sample")
    target = next(fn.id for fn in artifact.functions if fn.name == "repository")

    result = impact_analysis(artifact, target)

    assert result["target"] == target
    assert any(item["symbol_id"].endswith(":service") for item in result["impacted_callers"])


def test_analyzer_builds_route_io_reference_and_review_evidence(tmp_path: Path) -> None:
    repo = tmp_path / "sample"
    repo.mkdir()
    (repo / "api.py").write_text(
        """
class App:
    def get(self, path):
        def wrapper(fn):
            return fn
        return wrapper

app = App()

@app.get("/users")
def users(db):
    return load_users(db)

def load_users(db):
    return db.execute("select * from users")
""".strip(),
        encoding="utf-8",
    )

    artifact = RepositoryAnalyzer().analyze(repo, project_id="sample")
    route_edges = [edge for edge in artifact.edges if edge.type == "ROUTES_TO"]
    read_edges = [edge for edge in artifact.edges if edge.type == "READS"]
    ref_edges = [edge for edge in artifact.edges if edge.type == "REFERENCES"]
    target = next(fn.id for fn in artifact.functions if fn.name == "users")

    assert route_edges
    assert read_edges
    assert ref_edges
    assert any(edge.target == target for edge in route_edges)
    assert diagram_payload(artifact, "architecture")["mermaid"].startswith("architecture-beta")

    review = review_diff(
        artifact,
        "diff --git a/api.py b/api.py\n--- a/api.py\n+++ b/api.py\n@@ -1 +1 @@\n+print('change')\n",
    )
    assert review["touched_files"] == ["api.py"]
    assert review["evidence_gate"]["requires_file_path"] is True
