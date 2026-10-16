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


def test_python_calls_respect_class_and_import_scope(tmp_path):
    (tmp_path/'app.py').write_text('''from helpers import load as imported_load
class First:
    def resolve(self):
        return 1
class Second:
    def resolve(self):
        return 2
    def run(self):
        return self.resolve()
def main():
    return imported_load()
def dynamic(load):
    return load()
def external(client):
    return client.resolve()
''')
    (tmp_path/'helpers.py').write_text('def load():\n    return 3\n')
    (tmp_path/'unrelated.py').write_text('def resolve():\n    return 4\ndef load():\n    return 5\n')
    artifact=RepositoryAnalyzer().analyze(tmp_path)
    calls={(edge.source,edge.target) for edge in artifact.edges if edge.type=='CALLS'}
    assert ('method:app.py:Second.run','method:app.py:Second.resolve') in calls
    assert ('function:app.py:main','function:helpers.py:load') in calls
    assert not any(source in {'function:app.py:dynamic','function:app.py:external'} for source,target in calls)


def test_repeated_python_definitions_persist_without_symbol_id_collisions(tmp_path):
    from repo_intelligence.storage import ArtifactStore
    (tmp_path/'overloads.py').write_text('''from typing import overload
@overload
def parse(value: str) -> str: ...
@overload
def parse(value: int) -> int: ...
def parse(value):
    return value
class Config:
    @property
    def value(self):
        return self._value
    @value.setter
    def value(self, data):
        self._value = data
''')
    artifact=RepositoryAnalyzer().analyze(tmp_path,'overloads')
    assert len(artifact.functions) == 5
    assert len({fn.id for fn in artifact.functions}) == 5
    store=ArtifactStore()
    store.save(artifact)
    loaded=store.get('overloads')
    assert len(loaded.functions) == 5
    assert len({node.id for node in loaded.nodes}) == len(loaded.nodes)
