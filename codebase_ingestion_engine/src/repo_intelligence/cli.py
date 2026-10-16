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

    backup = subparsers.add_parser('backup', help='Back up SQLite and verify an isolated restore')
    backup.add_argument('destination')
    verify = subparsers.add_parser('verify-backup', help='Verify an isolated restore without changing the live database')
    verify.add_argument('backup_path')
    evaluate = subparsers.add_parser('evaluate', help='Evaluate pinned real repositories and source-grounded explanations')
    evaluate.add_argument('--suite', default='evals/repositories.json')
    evaluate.add_argument('--checkout-root', required=True)
    evaluate.add_argument('--output', required=True)
    evaluate.add_argument('--live-ai', action='store_true')
    evaluate.add_argument('--judge-model')
    evaluate.add_argument('--fast-judge-model')
    evaluate.add_argument('--policy')
    calibrate = subparsers.add_parser('calibrate-judge', help='Freeze a workload-specific confidence gate from human labels')
    calibrate.add_argument('records')
    calibrate.add_argument('--fast-model', required=True)
    calibrate.add_argument('--strong-model', required=True)
    calibrate.add_argument('--output', required=True)

    args = parser.parse_args()
    if args.command in {'evaluate', 'calibrate-judge'}:
        from .evaluation import evaluate_suite, calibrate
        if args.command == 'evaluate':
            policy = json.loads(Path(args.policy).read_text()) if args.policy else None
            result = evaluate_suite(args.suite, args.checkout_root, args.live_ai, args.judge_model, args.fast_judge_model, policy)
        else:
            result = calibrate(json.loads(Path(args.records).read_text()), args.fast_model, args.strong_model)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        # Live evals can contain private source excerpts; create owner-only artifacts.
        import os
        descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w') as handle:
            json.dump(result, handle, indent=2)
        print(json.dumps({'output':str(output),'deterministic_pass':result.get('deterministic_pass'),
                          'semantic_pass':result.get('semantic_pass'),'threshold':result.get('threshold')}))
        if args.command == 'evaluate' and (not result['deterministic_pass'] or args.live_ai and result['semantic_pass'] is False):
            raise SystemExit(1)
        return
    if args.command in {'backup', 'verify-backup'}:
        from .operations import backup_database, verify_backup
        from .settings import get_settings
        result = backup_database(get_settings().database_url, args.destination) if args.command == 'backup' else verify_backup(args.backup_path)
        print(json.dumps(result, indent=2))
        return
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
