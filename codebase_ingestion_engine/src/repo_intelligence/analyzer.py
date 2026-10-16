from __future__ import annotations

import ast
import hashlib
import os
import subprocess
from pathlib import Path
from typing import Iterable, Optional, Union

from .javascript import parse_javascript, SUFFIXES
from .cfamily import parse_cfamily, SUFFIXES as CFAMILY_SUFFIXES

from .models import (
    DiagramSet,
    FileRecord,
    FunctionRecord,
    GraphEdge,
    GraphNode,
    Hotspot,
    IngestionArtifact,
    QualityFinding,
    SourceSpan,
)


IGNORE_DIRS = {
    ".git",
    ".next",
    "coverage",
    ".hg",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "dist",
    "build",
}

ENTRYPOINT_NAMES = {"main", "handler", "lambda_handler", "run", "app", "create_app", "cli"}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "route", "websocket"}
DB_READ_CALLS = {"execute", "fetchone", "fetchall", "fetchmany", "scalar", "read_sql", "select", "query"}
DB_WRITE_CALLS = {"insert", "update", "delete", "commit", "add", "merge", "bulk_save_objects", "executemany"}
EXTERNAL_CALL_PREFIXES = {"requests", "httpx", "urllib", "boto3", "openai", "google", "anthropic"}


class RepositoryAnalyzer:
    """Builds a deterministic code graph from a Python repository."""

    def analyze(self, repo_path: Union[str, Path], project_id: Optional[str] = None) -> IngestionArtifact:
        root = Path(repo_path).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise ValueError(f"Repository path does not exist or is not a directory: {root}")

        project_id = project_id or self._stable_id(str(root))
        repo_node_id = f"repo:{root.name}"
        nodes: dict[str, GraphNode] = {
            repo_node_id: GraphNode(id=repo_node_id, type="repository", name=root.name)
        }
        edges: dict[str, GraphEdge] = {}
        files: list[FileRecord] = []
        functions: list[FunctionRecord] = []
        imports_by_file: dict[str, list[tuple[str, int, Optional[str]]]] = {}
        used_names_by_file: dict[str, set[str]] = {}
        raw_calls: list[tuple[str, str, int]] = []
        raw_refs: list[tuple[str, str, int]] = []
        warnings: list[str] = []
        python_bindings: dict[str, dict[str, str]] = {}

        for file_path in self._iter_python_files(root):
            relative_path = file_path.relative_to(root).as_posix()
            source = file_path.read_text(encoding="utf-8", errors="ignore")
            lines = source.splitlines()
            try:
                tree = ast.parse(source)
            except SyntaxError as error:
                warnings.append(f'{relative_path}:{error.lineno or 1}: Python syntax could not be parsed; this file was skipped.')
                continue

            file_node_id = f"file:{relative_path}"
            file_imports = self._imports(tree)
            imports_by_file[relative_path] = file_imports
            python_bindings[relative_path] = self._python_bindings(tree, relative_path)
            used_names_by_file[relative_path] = {
                node.id for node in ast.walk(tree) if isinstance(node, ast.Name)
            }

            class_names = [node.name for node in tree.body if isinstance(node, ast.ClassDef)]
            top_functions = [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
            files.append(
                FileRecord(
                    path=relative_path,
                    size=file_path.stat().st_size,
                    lines=len(lines),
                    imports=[imp for imp, _, _ in file_imports],
                    classes=class_names,
                    functions=top_functions,
                )
            )
            nodes[file_node_id] = GraphNode(
                id=file_node_id,
                type="file",
                name=relative_path,
                span=SourceSpan(file_path=relative_path, line_start=1, line_end=max(len(lines), 1)),
                metadata={"module": self._module_name(relative_path)},
            )
            self._edge(edges, "CONTAINS", repo_node_id, file_node_id)

            for imp, line, _alias in file_imports:
                module_node_id = f"module:{imp}"
                nodes.setdefault(module_node_id, GraphNode(id=module_node_id, type="module", name=imp))
                self._edge(
                    edges,
                    "IMPORTS",
                    file_node_id,
                    module_node_id,
                    SourceSpan(file_path=relative_path, line_start=line, line_end=line),
                )

            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    class_id = f"class:{relative_path}:{node.name}"
                    nodes[class_id] = GraphNode(
                        id=class_id,
                        type="class",
                        name=node.name,
                        span=SourceSpan(
                            file_path=relative_path,
                            line_start=node.lineno,
                            line_end=getattr(node, "end_lineno", node.lineno),
                        ),
                    )
                    self._edge(edges, "DEFINES", file_node_id, class_id)
                    for child in node.body:
                        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            record = self._function_record(relative_path, child, source, node.name)
                            self._register_function(record, child, nodes, edges, class_id, raw_calls, raw_refs)
                            functions.append(record)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    record = self._function_record(relative_path, node, source)
                    self._register_function(record, node, nodes, edges, file_node_id, raw_calls, raw_refs)
                    functions.append(record)

        js_bindings: dict[str, list[dict]] = {}
        for parsed in parse_javascript(root, IGNORE_DIRS) + parse_cfamily(root, IGNORE_DIRS):
            warnings.extend(parsed['warnings'])
            if parsed['warnings'] and parsed['language'] in {'javascript', 'typescript'}:
                continue
            relative_path = parsed['path']
            file_id = f"file:{relative_path}"
            file = FileRecord(path=relative_path, language=parsed['language'], size=parsed['size'],
                              lines=parsed['lines'], imports=parsed['imports'],
                              classes=[item['name'] for item in parsed['classes']],
                              functions=[item['qualified_name'] for item in parsed['functions']])
            files.append(file)
            nodes[file_id] = GraphNode(id=file_id, type='file', name=relative_path,
                                       span=SourceSpan(file_path=relative_path, line_end=max(file.lines, 1)),
                                       metadata={'language': file.language})
            self._edge(edges, 'CONTAINS', repo_node_id, file_id)
            js_bindings[relative_path] = parsed['bindings']
            for module in file.imports:
                module_id = f'module:{module}'
                nodes.setdefault(module_id, GraphNode(id=module_id, type='module', name=module))
                self._edge(edges, 'IMPORTS', file_id, module_id, SourceSpan(file_path=relative_path))
            for cls in parsed['classes']:
                class_id = f"class:{relative_path}:{cls['name']}"
                nodes[class_id] = GraphNode(id=class_id, type='class', name=cls['name'],
                    span=SourceSpan(file_path=relative_path, line_start=cls['line_start'], line_end=cls['line_end']))
                self._edge(edges, 'DEFINES', file_id, class_id)
            for item in parsed['functions']:
                record = FunctionRecord.model_validate(item)
                functions.append(record)
                nodes[record.id] = GraphNode(id=record.id, type=record.kind, name=record.qualified_name,
                    span=SourceSpan(file_path=relative_path, line_start=record.line_start, line_end=record.line_end),
                    metadata={'parameters': record.parameters, 'is_entrypoint': record.is_entrypoint, 'language': file.language})
                owner = f"class:{relative_path}:{(item.get('class_name') or record.qualified_name.rsplit('.', 1)[0])}" if record.kind == 'method' else file_id
                self._edge(edges, 'DEFINES', owner, record.id)
            raw_calls.extend((item['caller_id'], item['name'], item['line']) for item in parsed['calls'])
            raw_refs.extend((item['caller_id'], item['name'], item['line']) for item in parsed['references'])

        if not files:
            detail = ' '.join(warnings[:2]) if warnings else 'Supported source languages are Python, JavaScript, TypeScript, C++, and C#.'
            raise ValueError('No analyzable source files were found. ' + detail)

        # Resolve imports to source files when there is one unambiguous match.
        import posixpath
        file_paths = {file.path for file in files}
        for edge in edges.values():
            if edge.type != 'IMPORTS' or not edge.target.startswith('module:'):
                continue
            module = edge.target.removeprefix('module:')
            source_path = edge.source.removeprefix('file:')
            base = posixpath.normpath(posixpath.join(posixpath.dirname(source_path), module))
            if Path(source_path).suffix in SUFFIXES and module.startswith('.'):
                candidates = {base} | {base + suffix for suffix in SUFFIXES} | {base+'/index'+suffix for suffix in SUFFIXES}
            elif Path(source_path).suffix in CFAMILY_SUFFIXES:
                candidates = {base, module}
            elif Path(source_path).suffix == '.py' and not module.startswith('.'):
                candidates = {module.replace('.', '/')+'.py', module.replace('.', '/')+'/__init__.py'}
            else:
                candidates = set()
            matches = candidates & file_paths
            if len(matches) == 1:
                edge.target = 'file:' + next(iter(matches))
        referenced = {edge.target for edge in edges.values()} | {edge.source for edge in edges.values()}
        nodes = {key: node for key, node in nodes.items() if node.type != 'module' or key in referenced}

        symbol_index = self._symbol_index(functions)
        function_by_id = {fn.id: fn for fn in functions}
        class_symbol_index = self._class_symbol_index(nodes)

        for caller_id, call_name, line in raw_calls:
            caller = function_by_id[caller_id]
            if Path(caller.file_path).suffix in CFAMILY_SUFFIXES:
                target_id = self._resolve_cfamily_call(call_name, caller, functions)
            elif Path(caller.file_path).suffix in SUFFIXES:
                target_id = self._resolve_js_call(call_name, caller, functions, js_bindings)
            else:
                target_id = self._resolve_call(call_name, caller_id, symbol_index, function_by_id, python_bindings)
            span = SourceSpan(file_path=caller.file_path, line_start=line, line_end=line)
            if target_id:
                caller.calls.append(target_id)
                edge_type = "TESTS" if self._is_test_file(caller.file_path) else "CALLS"
                self._edge(
                    edges,
                    edge_type,
                    caller_id,
                    target_id,
                    span,
                    confidence=0.72 if "." in call_name else 0.9,
                    metadata={"call": call_name},
                )
            self._add_io_edges(edges, nodes, caller_id, call_name, span)

        for referrer_id, ref_name, line in raw_refs:
            referrer_record = function_by_id[referrer_id]
            if Path(referrer_record.file_path).suffix in SUFFIXES:
                target_id = self._resolve_js_call(ref_name, referrer_record, functions, js_bindings)
            else:
                target_id = self._resolve_reference(ref_name, referrer_id, symbol_index, class_symbol_index, function_by_id, python_bindings)
            if not target_id or target_id == referrer_id:
                continue
            referrer = function_by_id[referrer_id]
            referrer.references.append(target_id)
            edge_type = "TESTS" if self._is_test_file(referrer.file_path) else "REFERENCES"
            self._edge(
                edges,
                edge_type,
                referrer_id,
                target_id,
                SourceSpan(file_path=referrer.file_path, line_start=line, line_end=line),
                confidence=0.68,
                metadata={"reference": ref_name},
            )

        churn_by_file = self._git_churn(root)
        quality_findings = self._quality_findings(functions, edges.values(), imports_by_file, used_names_by_file)
        hotspots = self._hotspots(functions, edges.values(), churn_by_file)
        diagrams = self._diagrams(root.name, files, functions, edges.values())

        for edge in edges.values():
            source = nodes.get(edge.source)
            target = nodes.get(edge.target)
            span = edge.span or (source.span if source else None) or (target.span if target else None)
            if span and Path(span.file_path).suffix in SUFFIXES:
                edge.extraction_method = 'typescript_ast'
            elif span and Path(span.file_path).suffix in CFAMILY_SUFFIXES:
                edge.extraction_method = 'tree_sitter'

        from .reports import collect_manifests
        return IngestionArtifact(
            manifests=collect_manifests(root),
            project_id=project_id,
            repo_path=str(root),
            repo_name=root.name,
            files=files,
            functions=functions,
            nodes=list(nodes.values()),
            edges=list(edges.values()),
            quality_findings=quality_findings,
            hotspots=hotspots,
            architecture_mermaid=diagrams.flowchart,
            diagrams=diagrams,
            analysis_warnings=warnings,
        )

    def _resolve_cfamily_call(self, name, caller, functions):
        name = name.removeprefix('this.')
        scope = caller.qualified_name.rsplit('.', 1)[0] if '.' in caller.qualified_name else ''
        scoped = f'{scope}.{name}' if scope else name
        candidates = [fn for fn in functions if fn.qualified_name in {name, scoped}]
        if len(candidates) == 1:
            return candidates[0].id
        same_file = [fn for fn in functions if fn.file_path == caller.file_path and fn.name == name]
        return same_file[0].id if len(same_file) == 1 else None

    def _resolve_js_call(self, name, caller, functions, bindings):
        """Resolve local symbols and explicit relative imports, without global-name guesses."""
        local = [fn for fn in functions if fn.file_path == caller.file_path and
                 (fn.name == name or fn.qualified_name == name or
                  (name.startswith('this.') and fn.qualified_name == caller.qualified_name.rsplit('.', 1)[0] + '.' + name[5:]))]
        if len(local) == 1:
            return local[0].id
        root_name = name.split('.')[0]
        for binding in bindings.get(caller.file_path, []):
            if binding['local'] != root_name or not binding['module'].startswith('.'):
                continue
            import posixpath
            base = posixpath.normpath(posixpath.join(posixpath.dirname(caller.file_path), binding['module']))
            candidates = {base} | {base + suffix for suffix in SUFFIXES} | {base + '/index' + suffix for suffix in SUFFIXES}
            exported = name.split('.')[-1] if binding['exported'] == '*' else binding['exported']
            targets = [fn for fn in functions if fn.file_path in candidates and
                       (fn.name == exported or (exported == 'default' and fn.is_entrypoint))]
            if len(targets) == 1:
                return targets[0].id
        return None

    def _register_function(
        self,
        record: FunctionRecord,
        node: Union[ast.FunctionDef, ast.AsyncFunctionDef],
        nodes: dict[str, GraphNode],
        edges: dict[str, GraphEdge],
        owner_id: str,
        raw_calls: list[tuple[str, str, int]],
        raw_refs: list[tuple[str, str, int]],
    ) -> None:
        # Overloads, property setters, and repeated definitions share a name.
        # Keep every source definition without colliding in persistent symbol tables.
        if record.id in nodes:
            record.id += f':{record.line_start}'
        nodes[record.id] = GraphNode(
            id=record.id,
            type="method" if record.kind == "method" else "function",
            name=record.qualified_name,
            span=SourceSpan(file_path=record.file_path, line_start=record.line_start, line_end=record.line_end),
            metadata={
                "parameters": record.parameters,
                "decorators": record.decorators,
                "docstring": record.docstring,
                "is_entrypoint": record.is_entrypoint,
            },
        )
        self._edge(edges, "DEFINES", owner_id, record.id)
        self._route_edges(record, node, nodes, edges)
        self._cli_edges(record, node, nodes, edges)
        for call_name, line in self._calls(node):
            raw_calls.append((record.id, call_name, line))
        for ref_name, line in self._references(node):
            raw_refs.append((record.id, ref_name, line))

    def _iter_python_files(self, root: Path) -> Iterable[Path]:
        for current_root, dirs, files in os.walk(root):
            dirs[:] = [directory for directory in dirs if directory not in IGNORE_DIRS]
            for name in files:
                candidate = Path(current_root) / name
                if name.endswith(".py") and not candidate.is_symlink():
                    yield candidate

    def _imports(self, tree: ast.AST) -> list[tuple[str, int, Optional[str]]]:
        imports: list[tuple[str, int, Optional[str]]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append((alias.name, node.lineno, alias.asname or alias.name.split(".")[0]))
            elif isinstance(node, ast.ImportFrom):
                module = "." * node.level + (node.module or "")
                for alias in node.names:
                    imports.append((f"{module}.{alias.name}".strip("."), node.lineno, alias.asname or alias.name))
        return imports

    def _python_bindings(self, tree, file_path):
        bindings = {}
        package = file_path.removesuffix('.py').split('.') if '/' not in file_path else file_path.removesuffix('.py').split('/')
        package = package[:-1]
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    bindings[alias.asname or alias.name.split('.')[0]] = alias.name if alias.asname else alias.name.split('.')[0]
            elif isinstance(node, ast.ImportFrom):
                base = package[:len(package)-node.level+1] if node.level else []
                module = '.'.join(base + ([node.module] if node.module else []))
                for alias in node.names:
                    if alias.name != '*':
                        bindings[alias.asname or alias.name] = '.'.join(filter(None, [module, alias.name]))
        return bindings

    def _function_record(
        self,
        file_path: str,
        node: Union[ast.FunctionDef, ast.AsyncFunctionDef],
        source: str,
        class_name: Optional[str] = None,
    ) -> FunctionRecord:
        qualified_name = f"{class_name}.{node.name}" if class_name else node.name
        decorators = [decorator for decorator in [self._decorator_name(item) for item in node.decorator_list] if decorator]
        return FunctionRecord(
            id=f"{'method' if class_name else 'function'}:{file_path}:{qualified_name}",
            name=node.name,
            qualified_name=qualified_name,
            kind="method" if class_name else "function",
            file_path=file_path,
            line_start=node.lineno,
            line_end=getattr(node, "end_lineno", node.lineno),
            parameters=[arg.arg for arg in node.args.args],
            decorators=decorators,
            docstring=ast.get_docstring(node),
            is_entrypoint=(
                node.name in ENTRYPOINT_NAMES
                or file_path.endswith("__main__.py")
                or any(self._is_route_decorator(item) or self._is_cli_decorator(item) for item in decorators)
            ),
            code=ast.get_source_segment(source, node) or "",
        )

    def _calls(self, node: ast.AST) -> list[tuple[str, int]]:
        calls: list[tuple[str, int]] = []
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                name = self._call_name(child.func)
                if name:
                    calls.append((name, getattr(child, "lineno", 1)))
        return calls

    def _references(self, node: ast.AST) -> list[tuple[str, int]]:
        references: list[tuple[str, int]] = []
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                references.append((child.id, getattr(child, "lineno", 1)))
        return references

    def _call_name(self, node: ast.AST) -> Optional[str]:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            base = self._call_name(node.value)
            return f"{base}.{node.attr}" if base else node.attr
        return None

    def _decorator_name(self, node: ast.AST) -> Optional[str]:
        if isinstance(node, ast.Call):
            return self._call_name(node.func)
        return self._call_name(node)

    def _route_edges(
        self,
        record: FunctionRecord,
        node: Union[ast.FunctionDef, ast.AsyncFunctionDef],
        nodes: dict[str, GraphNode],
        edges: dict[str, GraphEdge],
    ) -> None:
        for decorator in node.decorator_list:
            name = self._decorator_name(decorator)
            if not name or not self._is_route_decorator(name):
                continue
            method = name.split(".")[-1].upper()
            if method == "ROUTE":
                method = "ANY"
            path = self._decorator_path(decorator) or f"/{record.qualified_name}"
            route_id = f"route:{method}:{path}"
            nodes.setdefault(
                route_id,
                GraphNode(
                    id=route_id,
                    type="route",
                    name=f"{method} {path}",
                    span=SourceSpan(file_path=record.file_path, line_start=record.line_start, line_end=record.line_start),
                    metadata={"method": method, "path": path, "decorator": name},
                ),
            )
            self._edge(
                edges,
                "ROUTES_TO",
                route_id,
                record.id,
                SourceSpan(file_path=record.file_path, line_start=record.line_start, line_end=record.line_start),
                metadata={"decorator": name},
            )

    def _cli_edges(
        self,
        record: FunctionRecord,
        node: Union[ast.FunctionDef, ast.AsyncFunctionDef],
        nodes: dict[str, GraphNode],
        edges: dict[str, GraphEdge],
    ) -> None:
        for decorator in node.decorator_list:
            name = self._decorator_name(decorator)
            if not name or not self._is_cli_decorator(name):
                continue
            command_name = self._decorator_path(decorator) or record.name.replace("_", "-")
            cli_id = f"cli_command:{command_name}"
            nodes.setdefault(
                cli_id,
                GraphNode(
                    id=cli_id,
                    type="cli_command",
                    name=command_name,
                    span=SourceSpan(file_path=record.file_path, line_start=record.line_start, line_end=record.line_start),
                    metadata={"decorator": name},
                ),
            )
            self._edge(
                edges,
                "ROUTES_TO",
                cli_id,
                record.id,
                SourceSpan(file_path=record.file_path, line_start=record.line_start, line_end=record.line_start),
                metadata={"decorator": name},
            )

    def _decorator_path(self, decorator: ast.AST) -> Optional[str]:
        if not isinstance(decorator, ast.Call):
            return None
        for arg in decorator.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                return arg.value
        for keyword in decorator.keywords:
            if keyword.arg in {"path", "name"} and isinstance(keyword.value, ast.Constant):
                if isinstance(keyword.value.value, str):
                    return keyword.value.value
        return None

    def _is_route_decorator(self, name: str) -> bool:
        return name.split(".")[-1] in HTTP_METHODS

    def _is_cli_decorator(self, name: str) -> bool:
        suffix = name.split(".")[-1]
        return suffix in {"command", "group", "callback"} or name.startswith("click.") or name.startswith("typer.")

    def _add_io_edges(
        self,
        edges: dict[str, GraphEdge],
        nodes: dict[str, GraphNode],
        caller_id: str,
        call_name: str,
        span: SourceSpan,
    ) -> None:
        terminal = call_name.split(".")[-1]
        if terminal in DB_READ_CALLS:
            db_id = "database:unknown"
            nodes.setdefault(db_id, GraphNode(id=db_id, type="database", name="database"))
            self._edge(edges, "READS", caller_id, db_id, span, confidence=0.55, metadata={"call": call_name})
        if terminal in DB_WRITE_CALLS:
            db_id = "database:unknown"
            nodes.setdefault(db_id, GraphNode(id=db_id, type="database", name="database"))
            self._edge(edges, "WRITES", caller_id, db_id, span, confidence=0.55, metadata={"call": call_name})
        if call_name.split(".")[0] in EXTERNAL_CALL_PREFIXES:
            resource_id = f"external_resource:{call_name.split('.')[0]}"
            nodes.setdefault(resource_id, GraphNode(id=resource_id, type="external_resource", name=call_name.split(".")[0]))
            self._edge(edges, "USES", caller_id, resource_id, span, confidence=0.6, metadata={"call": call_name})

    def _symbol_index(self, functions: list[FunctionRecord]) -> dict[str, list[str]]:
        index: dict[str, list[str]] = {}
        for fn in functions:
            for key in {fn.name, fn.qualified_name, fn.qualified_name.split(".")[-1]}:
                index.setdefault(key, []).append(fn.id)
        return index

    def _class_symbol_index(self, nodes: dict[str, GraphNode]) -> dict[str, list[str]]:
        index: dict[str, list[str]] = {}
        for node in nodes.values():
            if node.type == "class":
                index.setdefault(node.name, []).append(node.id)
        return index

    def _resolve_call(
        self,
        call_name: str,
        caller_id: str,
        symbol_index: dict[str, list[str]],
        function_by_id: dict[str, FunctionRecord],
        bindings=None,
    ) -> Optional[str]:
        caller = function_by_id[caller_id]
        root_name = call_name.split('.')[0]
        if root_name in caller.parameters and root_name not in {'self', 'cls'}:
            return None
        qualified = call_name
        if call_name.startswith(('self.', 'cls.')):
            if '.' not in caller.qualified_name:
                return None
            qualified = caller.qualified_name.rsplit('.', 1)[0] + '.' + call_name.split('.', 1)[1]
        local = [fn.id for fn in function_by_id.values() if fn.file_path == caller.file_path and fn.qualified_name == qualified]
        if len(local) == 1:
            return local[0]
        imported = (bindings or {}).get(caller.file_path, {}).get(root_name)
        if not imported:
            return None
        expanded = imported + call_name[len(root_name):]
        candidates = []
        for fn in function_by_id.values():
            full_name = self._module_name(fn.file_path).removesuffix('.__init__') + '.' + fn.qualified_name
            if full_name == expanded or full_name.endswith('.' + expanded):
                candidates.append(fn.id)
        return candidates[0] if len(candidates) == 1 else None

    def _resolve_reference(
        self,
        ref_name: str,
        referrer_id: str,
        symbol_index: dict[str, list[str]],
        class_symbol_index: dict[str, list[str]],
        function_by_id: dict[str, FunctionRecord],
        bindings=None,
    ) -> Optional[str]:
        resolved = self._resolve_call(ref_name, referrer_id, symbol_index, function_by_id, bindings)
        if resolved:
            return resolved
        referrer = function_by_id[referrer_id]
        if ref_name in referrer.parameters:
            return None
        candidates = [key for key in class_symbol_index.get(ref_name, []) if key.startswith('class:' + referrer.file_path + ':')]
        return candidates[0] if len(candidates) == 1 else None

    def _quality_findings(
        self,
        functions: list[FunctionRecord],
        edges: Iterable[GraphEdge],
        imports_by_file: dict[str, list[tuple[str, int, Optional[str]]]],
        used_names_by_file: dict[str, set[str]],
    ) -> list[QualityFinding]:
        incoming = {edge.target for edge in edges if edge.type in {"CALLS", "REFERENCES", "ROUTES_TO", "TESTS"}}
        findings: list[QualityFinding] = []
        for fn in functions:
            # Python heuristics are not valid for exported JavaScript/browser callbacks.
            if Path(fn.file_path).suffix in SUFFIXES | CFAMILY_SUFFIXES:
                continue
            if fn.id in incoming or fn.name.startswith("_") or fn.name in ENTRYPOINT_NAMES or fn.is_entrypoint:
                continue
            if self._is_test_file(fn.file_path) or fn.decorators:
                continue
            findings.append(
                QualityFinding(
                    id=self._stable_id(f"dead:{fn.id}"),
                    type="dead_code",
                    title=f"{fn.qualified_name} has no internal callers or references",
                    file_path=fn.file_path,
                    line=fn.line_start,
                    symbol_id=fn.id,
                    evidence={"incoming_edges": 0},
                )
            )

        for file_path, imports in imports_by_file.items():
            used = used_names_by_file.get(file_path, set())
            for import_name, line, alias in imports:
                if import_name.startswith("__future__."):
                    continue
                local_name = alias or import_name.split(".")[0]
                if local_name not in used:
                    findings.append(
                        QualityFinding(
                            id=self._stable_id(f"unused:{file_path}:{line}:{import_name}"),
                            type="unused_import",
                            severity="info",
                            title=f"{import_name} appears unused",
                            file_path=file_path,
                            line=line,
                            evidence={"import": import_name},
                        )
                    )
        return findings

    def _hotspots(
        self,
        functions: list[FunctionRecord],
        edges: Iterable[GraphEdge],
        churn_by_file: dict[str, int],
    ) -> list[Hotspot]:
        fan_in: dict[str, int] = {}
        fan_out: dict[str, int] = {}
        for edge in edges:
            if edge.type in {"CALLS", "REFERENCES", "ROUTES_TO", "READS", "WRITES", "USES"}:
                fan_out[edge.source] = fan_out.get(edge.source, 0) + 1
                fan_in[edge.target] = fan_in.get(edge.target, 0) + 1
        records = []
        for fn in functions:
            churn = churn_by_file.get(fn.file_path, 0)
            score = fan_in.get(fn.id, 0) * 2 + fan_out.get(fn.id, 0) + min(churn, 40)
            if score:
                records.append(
                    Hotspot(
                        symbol_id=fn.id,
                        name=fn.qualified_name,
                        file_path=fn.file_path,
                        fan_in=fan_in.get(fn.id, 0),
                        fan_out=fan_out.get(fn.id, 0),
                        churn=churn,
                        score=score,
                    )
                )
        return sorted(records, key=lambda item: item.score, reverse=True)[:25]

    def _diagrams(
        self,
        repo_name: str,
        files: list[FileRecord],
        functions: list[FunctionRecord],
        edges: Iterable[GraphEdge],
    ) -> DiagramSet:
        edge_list = list(edges)
        return DiagramSet(
            flowchart=self._flowchart_mermaid(functions, edge_list),
            architecture=self._architecture_mermaid(files, edge_list),
            c4=self._c4_mermaid(repo_name, files),
        )

    def _flowchart_mermaid(self, functions: list[FunctionRecord], edges: Iterable[GraphEdge]) -> str:
        function_names = {fn.id: fn.qualified_name for fn in functions}
        lines = ["flowchart LR"]
        count = 0
        for edge in edges:
            if edge.type not in {"CALLS", "ROUTES_TO", "READS", "WRITES", "USES"}:
                continue
            if count >= 90:
                break
            source_id = self._mermaid_id(edge.source)
            target_id = self._mermaid_id(edge.target)
            source_label = function_names.get(edge.source, edge.source.split(":", 1)[-1])
            target_label = function_names.get(edge.target, edge.target.split(":", 1)[-1])
            lines.append(f'  {source_id}["{self._escape_mermaid(source_label)}"]')
            lines.append(f'  {target_id}["{self._escape_mermaid(target_label)}"]')
            lines.append(f"  {source_id} -- {edge.type} --> {target_id}")
            count += 1
        return "\n".join(lines)

    def _architecture_mermaid(self, files: list[FileRecord], edges: Iterable[GraphEdge]) -> str:
        imported_modules_by_file: dict[str, set[str]] = {}
        for edge in edges:
            if edge.type == "IMPORTS" and edge.source.startswith("file:") and edge.target.startswith("module:"):
                source = edge.source.removeprefix("file:")
                target = edge.target.removeprefix("module:")
                imported_modules_by_file.setdefault(source, set()).add(target.split(".")[0])

        lines = ["architecture-beta"]
        for file in files[:45]:
            file_id = self._mermaid_id(file.path)
            lines.append(f'  service {file_id}(server)[{self._escape_mermaid(file.path)}]')
            for module in sorted(imported_modules_by_file.get(file.path, set()))[:5]:
                module_id = self._mermaid_id(f"module_{module}")
                lines.append(f'  service {module_id}(cloud)[{self._escape_mermaid(module)}]')
                lines.append(f"  {file_id}:R --> L:{module_id}")
        return "\n".join(lines)

    def _c4_mermaid(self, repo_name: str, files: list[FileRecord]) -> str:
        directories = sorted({file.path.split("/", 1)[0] for file in files if "/" in file.path})[:10]
        if not directories:
            directories = ["application"]
        lines = [
            "C4Container",
            f'  title {self._escape_mermaid(repo_name)} containers',
            '  Person(dev, "Engineer", "Explores and reviews the repository")',
            f'  System_Boundary(repo, "{self._escape_mermaid(repo_name)}") {{',
        ]
        for directory in directories:
            lines.append(
                f'    Container({self._mermaid_id(directory)}, "{self._escape_mermaid(directory)}", "Python", "Code area")'
            )
        lines.append("  }")
        lines.append('  Rel(dev, repo, "queries code graph")')
        return "\n".join(lines)

    def _git_churn(self, root: Path) -> dict[str, int]:
        try:
            result = subprocess.run(
                ["git", "-C", str(root), "log", "--numstat", "--pretty=format:", "--"],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except Exception:
            return {}
        churn: dict[str, int] = {}
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) != 3 or not parts[2].endswith(".py"):
                continue
            added = int(parts[0]) if parts[0].isdigit() else 0
            deleted = int(parts[1]) if parts[1].isdigit() else 0
            churn[parts[2]] = churn.get(parts[2], 0) + added + deleted
        return churn

    def _is_test_file(self, file_path: str) -> bool:
        name = Path(file_path).name
        return file_path.startswith("tests/") or name.startswith("test_") or name.endswith("_test.py")

    def _module_name(self, file_path: str) -> str:
        return file_path.replace("/", ".").removesuffix(".py")

    def _edge(
        self,
        edges: dict[str, GraphEdge],
        edge_type: str,
        source: str,
        target: str,
        span: Optional[SourceSpan] = None,
        confidence: float = 1.0,
        metadata: Optional[dict] = None,
    ) -> None:
        edge_id = self._stable_id(f"{edge_type}:{source}:{target}:{span.line_start if span else ''}")
        edges[edge_id] = GraphEdge(
            id=edge_id,
            type=edge_type,
            source=source,
            target=target,
            span=span,
            confidence=confidence,
            metadata=metadata or {},
        )

    def _mermaid_id(self, value: str) -> str:
        return "n" + hashlib.sha1(value.encode()).hexdigest()[:10]

    def _stable_id(self, value: str) -> str:
        return hashlib.sha1(value.encode()).hexdigest()[:16]

    def _escape_mermaid(self, value: str) -> str:
        return value.replace('"', "'").replace("\n", " ")
