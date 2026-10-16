from __future__ import annotations

import argparse
import json
from pathlib import Path

from .analyzer import RepositoryAnalyzer


def main() -> None:
    parser = argparse.ArgumentParser(description="Repository Intelligence CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest = subparsers.add_parser("ingest", help="Analyze a repository and store/export artifacts")
    ingest.add_argument("repo_path")
    ingest.add_argument("--project-id")
    ingest.add_argument("--json-out", default=None)
    ingest.add_argument("--no-db", action="store_true")

    worker = subparsers.add_parser("worker", help="Process queued ingestion jobs")
    worker.add_argument("--once", action="store_true")
    worker.add_argument("--poll-seconds", type=float, default=None)

    args = parser.parse_args()
    if args.command == "ingest":
        artifact = RepositoryAnalyzer().analyze(args.repo_path, args.project_id)
        if not args.no_db:
            from .storage import ArtifactStore

            ArtifactStore().save(artifact)
            from .retrieval import index_project
            index_project(artifact)
        if args.json_out:
            output = Path(args.json_out)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(artifact.model_dump(mode="json"), indent=2), encoding="utf-8")
        print(
            json.dumps(
                {
                    "project_id": artifact.project_id,
                    "files": len(artifact.files),
                    "functions": len(artifact.functions),
                    "nodes": len(artifact.nodes),
                    "edges": len(artifact.edges),
                    "quality_findings": len(artifact.quality_findings),
                },
                indent=2,
            )
        )
    elif args.command == "worker":
        from .worker import run_worker

        run_worker(once=args.once, poll_seconds=args.poll_seconds)


if __name__ == "__main__":
    main()
