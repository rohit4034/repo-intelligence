"""Extensible, source-backed technology detection; no provider inference required."""
import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def catalog():
    return json.loads(Path(__file__).with_name('tech_stack_catalog.json').read_text())['technologies']


def detect_tech_stack(artifact):
    if not isinstance(artifact, dict):
        artifact = artifact.model_dump(mode='json')
    found = {}
    labels = {'python': 'Python', 'javascript': 'JavaScript', 'typescript': 'TypeScript',
              'cpp': 'C++', 'c++': 'C++', 'c': 'C', 'csharp': 'C#', 'c_sharp': 'C#'}
    def add(identity, name, category, source, path, detail, version=''):
        item = found.setdefault(identity, dict(id=identity, name=name, category=category, versions=[], evidence=[]))
        if version and version not in item['versions']:
            item['versions'].append(version)
        evidence = dict(source=source, file_path=path, detail=detail)
        if evidence not in item['evidence'] and len(item['evidence']) < 8:
            item['evidence'].append(evidence)
    rules = catalog()
    normalize = lambda value: value.lower().replace('_', '-')
    package_rules = {normalize(package): rule for rule in rules for package in rule['packages']}
    for file in artifact.get('files', []):
        language = file.get('language', '')
        if language:
            add('language:'+language, labels.get(language, language), 'language', 'source', file['path'], 'Analyzed source language')
        for module in file.get('imports', []):
            for rule in rules:
                if any(module == prefix or module.startswith(prefix+'.') or module.startswith(prefix+'/')
                       or (prefix.endswith(':') and module.startswith(prefix)) for prefix in rule['imports']):
                    add(rule['id'], rule['name'], rule['category'], 'import', file['path'], 'Observed import: '+module)
    for manifest in artifact.get('manifests', []):
        for dependency in manifest.get('dependencies', []):
            name = dependency.get('name', '')
            ecosystem = dependency.get('ecosystem', '')
            rule = package_rules.get(normalize(name))
            if ecosystem in {'node_runtime', 'dotnet_runtime'}:
                identity, title, category = ecosystem, name, 'runtime'
                if ecosystem == 'node_runtime':
                    identity, title = 'nodejs', 'Node.js APIs'
            elif rule:
                identity, title, category = rule['id'], rule['name'], rule['category']
            else:
                identity, title, category = ecosystem+':'+normalize(name), name, 'library'
            version = dependency.get('resolved') or dependency.get('declared') or ''
            add(identity, title, category, 'manifest', manifest['path'], 'Declared dependency: '+name, version)
    order = {key: index for index, key in enumerate(['language','framework','runtime','ai','data','tooling','testing','library'])}
    items = sorted(found.values(), key=lambda item: (order.get(item['category'], 99), item['name'].lower()))
    for item in items:
        item['basis'] = 'declared' if any(e['source'] == 'manifest' for e in item['evidence']) else 'imported' if any(e['source'] == 'import' for e in item['evidence']) else 'source'
    return dict(items=items, catalog_version=1,
                note='Detected from the imported snapshot. Imports indicate API or library usage, not a confirmed deployment. Versions are shown only when captured from dependency files.')
