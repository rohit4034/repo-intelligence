from pathlib import Path

import pytest

from repo_intelligence.analyzer import RepositoryAnalyzer


def test_javascript_modules_arrow_functions_and_import_alias_calls(tmp_path: Path):
    (tmp_path / 'entry.mjs').write_text("import { helper as run } from './service.mjs';\nexport default function handler() { return run(2); }\n")
    (tmp_path / 'service.mjs').write_text('export const helper = (value) => value + 1;\n')
    artifact = RepositoryAnalyzer().analyze(tmp_path)
    assert len(artifact.files) == 2
    assert {file.language for file in artifact.files} == {'javascript'}
    handler = next(fn for fn in artifact.functions if fn.name == 'handler')
    helper = next(fn for fn in artifact.functions if fn.name == 'helper')
    assert helper.id in handler.calls
    assert handler.line_start == 2
    assert 'return run(2)' in handler.code
    assert any(edge.source == handler.id and edge.target == helper.id and edge.type == 'CALLS' and edge.extraction_method == 'typescript_ast' for edge in artifact.edges)
    assert not artifact.quality_findings


def test_typescript_jsx_class_methods_and_expression_body_calls(tmp_path: Path):
    (tmp_path / 'app.tsx').write_text('''export const helper = (value: number): number => value + 1;
export const Widget = () => <div>{helper(1)}</div>;
export class Service {
  run(value: number) { return this.work(value); }
  work(value: number) { return helper(value); }
}
''')
    artifact = RepositoryAnalyzer().analyze(tmp_path)
    assert artifact.files[0].language == 'typescript'
    helper = next(fn for fn in artifact.functions if fn.name == 'helper')
    component = next(fn for fn in artifact.functions if fn.name == 'Widget')
    run = next(fn for fn in artifact.functions if fn.qualified_name == 'Service.run')
    work = next(fn for fn in artifact.functions if fn.qualified_name == 'Service.work')
    assert helper.id in component.calls
    assert work.id in run.calls
    assert run.kind == 'method'
    assert len({fn.id for fn in artifact.functions}) == len(artifact.functions)


def test_no_global_name_guess_across_unrelated_javascript_modules(tmp_path: Path):
    (tmp_path / 'app.js').write_text('export function main() { return helper(); }')
    (tmp_path / 'unrelated.js').write_text('export function helper() { return 1; }')
    artifact = RepositoryAnalyzer().analyze(tmp_path)
    main = next(fn for fn in artifact.functions if fn.name == 'main')
    assert main.calls == []


def test_unsupported_or_invalid_repository_does_not_succeed_with_zero_results(tmp_path: Path):
    (tmp_path / 'app.sql').write_text('SELECT 1;')
    with pytest.raises(ValueError, match='No analyzable source files'):
        RepositoryAnalyzer().analyze(tmp_path)
    (tmp_path / 'app.js').write_text('export function broken( {')
    with pytest.raises(ValueError, match='No analyzable source files'):
        RepositoryAnalyzer().analyze(tmp_path)


def test_mixed_python_and_javascript_are_both_indexed(tmp_path: Path):
    (tmp_path / 'app.py').write_text('def main():\n    return 1\n')
    (tmp_path / 'app.cjs').write_text('const helper = () => 1; module.exports = helper;')
    artifact = RepositoryAnalyzer().analyze(tmp_path)
    assert {file.language for file in artifact.files} == {'python', 'javascript'}
    assert len(artifact.functions) == 2
