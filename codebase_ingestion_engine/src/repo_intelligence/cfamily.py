"""Syntax-only C++ and C# extraction. No build scripts or repository code run."""
from pathlib import Path
import os

CPP = {'.cpp', '.cc', '.cxx', '.hpp', '.hh', '.hxx', '.h', '.c'}
CSHARP = {'.cs'}
SUFFIXES = CPP | CSHARP


def parse_cfamily(root: Path, ignored: set[str]) -> list[dict]:
    candidates = []
    for directory, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name not in ignored | {'bin', 'obj', '.vs'}]
        for name in files:
            path = Path(directory) / name
            if path.suffix.lower() in SUFFIXES and not path.is_symlink():
                candidates.append(path)
    if not candidates:
        return []
    from tree_sitter import Language, Parser
    import tree_sitter_cpp
    import tree_sitter_c_sharp
    parsers = {'cpp': Parser(Language(tree_sitter_cpp.language())),
               'csharp': Parser(Language(tree_sitter_c_sharp.language()))}
    output = []
    for path in candidates:
        language = 'csharp' if path.suffix.lower() in CSHARP else 'cpp'
        source = path.read_bytes()
        tree = parsers[language].parse(source)
        relative = path.relative_to(root).as_posix()
        result = dict(path=relative, language=language, size=len(source), lines=len(source.splitlines()),
                      imports=[], bindings=[], classes=[], functions=[], calls=[], references=[], warnings=[])
        if tree.root_node.has_error:
            result['warnings'].append(f'{relative}: syntax errors found; extraction may be incomplete.')
        def text(node):
            return source[node.start_byte:node.end_byte].decode('utf-8', errors='replace') if node else ''
        def declarator_name(node):
            if not node:
                return ''
            child = node.child_by_field_name('declarator')
            return declarator_name(child) if child else text(node).replace('::', '.')
        def visit(node, scopes=(), class_name=None, owner=None):
            if node.type in {'namespace_definition', 'namespace_declaration'}:
                name = text(node.child_by_field_name('name'))
                for child in node.named_children:
                    visit(child, scopes + (name,), class_name, owner)
                return
            if node.type in {'class_specifier', 'struct_specifier', 'class_declaration', 'struct_declaration', 'record_declaration', 'interface_declaration'}:
                name = text(node.child_by_field_name('name'))
                if name:
                    qualified = '.'.join(scopes + (name,))
                    result['classes'].append(dict(name=qualified, line_start=node.start_point.row+1, line_end=node.end_point.row+1))
                    for child in node.named_children:
                        visit(child, scopes + (name,), qualified, owner)
                    return
            if node.type in {'preproc_include', 'using_directive'}:
                name = text(node.child_by_field_name('path')) if node.type == 'preproc_include' else text(node).removeprefix('using ').rstrip(';')
                if name:
                    result['imports'].append(name.strip('<>"'))
            if node.type in {'function_definition', 'method_declaration', 'constructor_declaration', 'local_function_statement'}:
                body = node.child_by_field_name('body')
                if body:
                    declaration = node.child_by_field_name('declarator')
                    name = declarator_name(declaration) if declaration else text(node.child_by_field_name('name'))
                    if name:
                        qualified = '.'.join(scopes + (name,))
                        klass = class_name or (name.rsplit('.', 1)[0] if '.' in name else None)
                        params = node.child_by_field_name('parameters')
                        if not params and declaration:
                            cursor = declaration
                            while cursor and not params:
                                params = cursor.child_by_field_name('parameters')
                                cursor = cursor.child_by_field_name('declarator')
                        parameters = []
                        if params:
                            for parameter in params.named_children:
                                value = parameter.child_by_field_name('name') or parameter.child_by_field_name('declarator')
                                parameters.append(text(value) or text(parameter))
                        kind = 'method' if klass else 'function'
                        record = dict(id=f'{kind}:{relative}:{qualified}:{node.start_byte}', name=name.split('.')[-1],
                            qualified_name=qualified, class_name=klass, kind=kind, file_path=relative,
                            line_start=node.start_point.row+1, line_end=node.end_point.row+1,
                            parameters=parameters, decorators=[], calls=[], references=[],
                            is_entrypoint=name in {'main', 'Main'} or 'public' in text(node)[:120], code=text(node))
                        result['functions'].append(record)
                        visit(body, scopes, class_name, record)
                        return
            if owner and node.type in {'call_expression', 'invocation_expression'}:
                name = text(node.child_by_field_name('function')).replace('::', '.').replace('->', '.')
                if name:
                    result['calls'].append(dict(caller_id=owner['id'], name=name, line=node.start_point.row+1))
            for child in node.named_children:
                visit(child, scopes, class_name, owner)
        visit(tree.root_node)
        result['imports'] = sorted(set(result['imports']))
        output.append(result)
    return output
