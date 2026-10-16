"""Repository reports backed by saved manifests and official registry metadata."""
from __future__ import annotations
import json
import os
import re
import uuid
import sys
import sysconfig
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from typing import Literal, Optional
from pydantic import BaseModel, Field
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column
from . import storage

class ReportRow(storage.Base):
    __tablename__ = 'project_reports'
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict] = mapped_column(storage.json_type())

class ReportRequest(BaseModel):
    kind: Literal['current_state', 'dependencies', 'deprecations']
    use_ai: bool = False
    model_id: Optional[str] = Field(default=None, max_length=64)

SKIP = {'.git','node_modules','.venv','venv','vendor','dist','build','bin','obj','__pycache__'}


def import_inventory(artifact):
    """Observed Python imports are evidence, but never establish an installed version."""
    standard = set(getattr(sys, 'stdlib_module_names', ())) | set(sys.builtin_module_names)
    stdlib = Path(sysconfig.get_path('stdlib'))
    if stdlib.is_dir():
        standard.update(p.stem for p in stdlib.iterdir() if p.suffix == '.py' or p.is_dir())
    local = {part for file in artifact.files for part in Path(file.path).with_suffix('').parts}
    aliases = {'dotenv': 'python-dotenv', 'yaml': 'PyYAML', 'PIL': 'Pillow', 'cv2': 'opencv-python',
               'sklearn': 'scikit-learn', 'bs4': 'beautifulsoup4'}
    observed = {}
    for file in artifact.files:
        if file.language != 'python':
            continue
        for module in file.imports:
            root = module.split('.')[0]
            if not root or root in standard or root in local or root.startswith('_'):
                continue
            candidate = 'google-genai' if module == 'google.genai' or module.startswith('google.genai.') else aliases.get(root, root)
            item = observed.setdefault(candidate, dict(ecosystem='pypi', name=candidate, declared='not declared',
                resolved='', manifest=file.path, evidence_source='source_import', import_names=[], used_by=[]))
            if module not in item['import_names']:
                item['import_names'].append(module)
            if file.path not in item['used_by']:
                item['used_by'].append(file.path)
    return sorted(observed.values(), key=lambda item: item['name'].lower())

def collect_manifests(root):
    result=[]
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not (Path(directory)/d).is_symlink())
        for name in sorted(files):
            path=Path(directory)/name
            requirement_file = bool(re.fullmatch(r'requirements(?:[-_.][A-Za-z0-9_-]+)?\.(?:txt|in)', name))
            if name not in {'package.json','pyproject.toml','vcpkg.json','conanfile.txt','packages.config','.nvmrc','.node-version'} and not requirement_file and not name.endswith('.csproj'):
                continue
            if path.is_symlink() or path.stat().st_size > 500000 or len(result)>=80:
                continue
            text=path.read_text(errors='replace'); dependencies=[]
            def add(ecosystem, package, declared, resolved=''):
                dependencies.append(dict(ecosystem=ecosystem,name=package,declared=str(declared),resolved=resolved))
            try:
                if name=='package.json':
                    data=json.loads(text); lock={}
                    lockpath=path.with_name('package-lock.json')
                    if lockpath.exists() and not lockpath.is_symlink() and lockpath.stat().st_size<10000000:
                        lock=json.loads(lockpath.read_text())
                    if data.get('engines',{}).get('node'):
                        add('node_runtime','Node.js',data['engines']['node'])
                    for group in ('dependencies','devDependencies','optionalDependencies'):
                        for package, version in data.get(group,{}).items():
                            resolved=lock.get('packages',{}).get('node_modules/'+package,{}).get('version','') or lock.get('dependencies',{}).get(package,{}).get('version','')
                            add('npm',package,version,resolved)
                elif name in {'.nvmrc','.node-version'}:
                    add('node_runtime','Node.js',text.strip(),text.strip().removeprefix('v'))
                elif requirement_file or name=='pyproject.toml':
                    if name=='pyproject.toml':
                        import tomli
                        data=tomli.loads(text); entries=data.get('project',{}).get('dependencies',[])
                    else: entries=text.splitlines()
                    for value in entries:
                        match=re.match(r'^\s*([A-Za-z0-9_.-]+)(?:\[[^]]+\])?\s*([^;#]*)',value)
                        if match and not value.lstrip().startswith(('#','-')):
                            package,version=match.groups(); exact=re.fullmatch(r'==\s*([\w.+-]+)',version.strip())
                            add('pypi',package,version.strip() or '*',exact.group(1) if exact else '')
                elif name.endswith('.csproj') or name=='packages.config':
                    tree=ET.fromstring(text)
                    for item in tree.iter():
                        if item.tag.rsplit('}',1)[-1] in {'TargetFramework','TargetFrameworks'}:
                            for target in (item.text or '').split(';'):
                                match=re.fullmatch(r'net(\d+\.\d+)(?:-[\w.-]+)?',target)
                                if match: add('dotnet_runtime','.NET',target,match.group(1))
                        if item.tag.rsplit('}',1)[-1] in {'PackageReference','package'}:
                            package=item.get('Include') or item.get('Update') or item.get('id')
                            version=item.get('Version') or item.get('version') or next((x.text for x in item if x.tag.rsplit('}',1)[-1]=='Version'),'')
                            if package: add('nuget',package,version or '*',version if re.fullmatch(r'\d+(?:\.\d+)+(?:-[\w.-]+)?',version or '') else '')
                elif name=='vcpkg.json':
                    for value in json.loads(text).get('dependencies',[]):
                        add('vcpkg',value if isinstance(value,str) else value.get('name',''),'*')
                elif name=='conanfile.txt':
                    block=False
                    for line in text.splitlines():
                        if line.startswith('['): block=line.strip()=='[requires]'
                        elif block and '/' in line:
                            package,version=line.strip().split('/',1);add('conan',package,version,version)
            except (ValueError, OSError, ET.ParseError):
                pass
            locks = {'package-lock.json','npm-shrinkwrap.json','yarn.lock','pnpm-lock.yaml',
                     'poetry.lock','uv.lock','Pipfile.lock','requirements.lock','packages.lock.json'}
            lockfiles = [str((path.parent / filename).relative_to(root)) for filename in sorted(files)
                         if filename in locks and not (path.parent / filename).is_symlink()]
            result.append(dict(path=str(path.relative_to(root)),dependencies=dependencies,lockfiles=lockfiles))
    return result


def dependency_basis(manifests, dependencies, imports_only):
    files = sorted({manifest['path'] for manifest in manifests})
    locks = sorted({path for manifest in manifests for path in manifest.get('lockfiles', [])})
    lock_status = 'found' if locks else 'not_found' if manifests and all('lockfiles' in m for m in manifests) else 'not_recorded'
    exact = sum(bool(dep.get('resolved')) for dep in dependencies)
    if imports_only:
        title = 'Based on source imports — installed versions unknown'
        message = ('No supported requirements file, dependency manifest, or lockfile evidence was captured in this imported snapshot. '
                   'This report identifies libraries from source imports instead. Package names are inferred; installed versions, '
                   'deprecation status, and support dates cannot be confirmed. Your local files may differ from this snapshot.')
        mode = 'imports' if dependencies else 'none'
    else:
        title = 'Based on dependency files in the imported snapshot'
        message = 'Dependency declarations came from: '+', '.join(files)+'. '
        message += ('Lockfiles found: '+', '.join(locks)+'. ' if locks else
                    'No supported lockfile was found alongside these manifests. ' if lock_status == 'not_found' else
                    'Lockfile presence was not recorded for this snapshot. ')
        message += (f'Exact versions were captured for {exact} of {len(dependencies)} checked libraries. '
                    'Versions without an exact declaration or resolved lockfile entry remain unverified. '
                    'These files do not confirm what is currently installed or deployed.')
        mode = 'manifest'
    return dict(mode=mode,title=title,message=message,manifest_files=files,lockfiles=locks,
                lockfile_status=lock_status,exact_versions=exact,checked=len(dependencies))


def fetch_json(url):
    # URLs are assembled from fixed official origins, never repository-provided URLs.
    with urlopen(Request(url,headers={'User-Agent':'RepoIntelligence/1.0','Accept':'application/json'}),timeout=5) as response:
        content=response.read(12000001)
    if len(content)>12000000: raise ValueError('Registry response too large')
    return json.loads(content)


def check_dependency(dependency):
    item=dict(dependency,status='unknown',latest='',reason='Lifecycle status has not been verified.',action='Review the publisher’s support policy.',source_url='',checked_at=datetime.now(timezone.utc).isoformat())
    name=quote(item['name'],safe=''); version=item.get('resolved','')
    if not version and re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][\w.-]+)?',item['declared']): version=item['declared']
    item['resolved']=version
    try:
        if item['ecosystem'] in {'node_runtime','dotnet_runtime'}:
            if item['ecosystem']=='node_runtime':
                url='https://raw.githubusercontent.com/nodejs/Release/main/schedule.json'
                item['source_url']=url
                target=re.fullmatch(r'(?:v|\^|~)?(\d+)(?:\.(?:\d+|x))*',item['declared'])
                lifecycle=fetch_json(url).get('v'+target.group(1),{}) if target else {}
                end=lifecycle.get('end','')
            else:
                url='https://dotnetcli.blob.core.windows.net/dotnet/release-metadata/releases-index.json'
                item['source_url']=url
                lifecycle=next((v for v in fetch_json(url)['releases-index'] if v['channel-version']==version),{})
                end=lifecycle.get('eol-date','')
            if end:
                item.update(status='end_of_life' if end<datetime.now(timezone.utc).date().isoformat() else 'support_ending',reason=f'Published end of support: {end}. This is a declared repository target; the deployed runtime has not been verified.',action='Confirm the deployed runtime and plan an upgrade before the published support deadline.',end_of_support=end)
            else:
                item.update(reason='A single supported runtime target could not be confirmed from this declaration.',action='Pin a runtime version and check its official support schedule.')
            return item
        if item['ecosystem']=='npm':
            url='https://registry.npmjs.org/'+name;item['source_url']=url
            latest=fetch_json(url+'/latest');item['latest']=latest.get('version','')
            if version:
                exact=fetch_json(url+'/'+quote(version,safe=''));message=exact.get('deprecated')
                item.update(status='deprecated' if message else 'no_notice',reason=str(message) if message else 'No publisher deprecation notice for this exact version.',source_url=url+'/'+quote(version,safe=''))
        elif item['ecosystem']=='pypi':
            url='https://pypi.org/pypi/'+name;item['source_url']=url+'/json'
            latest=fetch_json(url+'/json');item['latest']=latest['info']['version']
            if version:
                exact=fetch_json(url+'/'+quote(version,safe='')+'/json');releases=exact.get('urls',[])
                yanked=bool(releases) and all(value.get('yanked') for value in releases)
                item.update(status='withdrawn' if yanked else 'no_notice',reason=next((value.get('yanked_reason') for value in releases if value.get('yanked_reason')), 'Publisher withdrew the release.') if yanked else 'No withdrawal flag on this release. PyPI does not establish a support end date.',source_url=url+'/'+quote(version,safe='')+'/json')
        elif item['ecosystem']=='nuget':
            url='https://api.nuget.org/v3/registration5-gz-semver2/'+name.lower();item['source_url']=url+'/index.json'
            versions=fetch_json('https://api.nuget.org/v3-flatcontainer/'+name.lower()+'/index.json')['versions']
            stable=[v for v in versions if '-' not in v];item['latest']=(stable or versions)[-1]
            if version:
                leaf=fetch_json(url+'/'+quote(version.lower(),safe='')+'.json');catalog=leaf.get('catalogEntry')
                if isinstance(catalog,str): catalog=fetch_json(catalog) if catalog.startswith('https://api.nuget.org/') else {}
                notice=(catalog or {}).get('deprecation')
                item.update(status='deprecated' if notice else 'no_notice',reason=json.dumps(notice) if notice else 'No publisher deprecation notice for this exact version.',source_url=url+'/'+quote(version.lower(),safe='')+'.json')
        if not version:
            item.update(status='unknown',reason='Only a version range was saved. An exact installed version is needed to verify lifecycle status.',action='Commit a lockfile or pin the version, then import again.')
        elif item['status'] in {'deprecated','withdrawn'}:
            item['action']='Plan a replacement or supported upgrade; test the affected files before changing it.'
        elif item['status']=='no_notice':
            current_match=re.fullmatch(r'(\d+)\.(\d+)\.(\d+)',version)
            latest_match=re.fullmatch(r'(\d+)\.(\d+)\.(\d+)',item['latest'])
            if current_match and latest_match and tuple(map(int,current_match.groups())) < tuple(map(int,latest_match.groups())):
                item.update(status='update_available',action='Review release notes and compatibility before upgrading.')
            else: item['action']='Keep monitoring publisher notices; no confirmed action from this check.'
    except Exception:
        item.update(status='unknown',reason='The official registry could not confirm this version during this check.',action='Retry this report or check the publisher’s support policy.')
    return item


def generate_report(artifact, kind, checker=check_dependency, use_ai=False, model_id=None):
    timestamp=datetime.now(timezone.utc).isoformat()
    modules={}
    for file in artifact.files:
        area=file.path.split('/')[0] if '/' in file.path else 'Root files'
        modules.setdefault(area,[]).append(file)
    sections=[dict(title='What is in this repository',body=f'{len(artifact.files)} analyzed files and {len(artifact.functions)} functions across '+', '.join(sorted({f.language for f in artifact.files}))+'.'),
        dict(title='Main areas',body='\n'.join(f'{area}: {len(files)} analyzed files' for area,files in sorted(modules.items()))),
        dict(title='Starting points',body='\n'.join(f'{fn.qualified_name} — {fn.file_path}:{fn.line_start}' for fn in sorted(artifact.functions,key=lambda fn:not fn.is_entrypoint)[:10])),
        dict(title='Analysis boundaries',body='Static source analysis does not prove runtime behavior. Dynamic calls, macros, reflection, generated code, and unresolved imports may be absent. '+ ' '.join(artifact.analysis_warnings[:8]))]
    dependencies=[]
    basis = None
    if kind!='current_state':
        declared=[dict(dep,manifest=manifest['path'],evidence_source='manifest') for manifest in artifact.manifests for dep in manifest['dependencies']]
        observed_only = not artifact.manifests
        if observed_only:
            declared = import_inventory(artifact)
        with ThreadPoolExecutor(max_workers=6) as pool:
            dependencies=list(pool.map(checker,declared[:24]))
        for item in dependencies:
            name=item['name'].lower().replace('-','_')
            if item.get('evidence_source') == 'source_import':
                item['status'] = 'unknown'
                item['reason'] = 'Observed in source imports. No manifest or installed version is available, so deprecation and support status cannot be verified.' + (' The registry publishes version '+item['latest']+'.' if item.get('latest') else ' The package distribution could not be confirmed from the registry.')
                item['action'] = 'Add a dependency manifest and lockfile with exact versions, then refresh the repository snapshot.'
            else:
                item['used_by']=[f.path for f in artifact.files if any(name in imp.lower().replace('-','_') for imp in f.imports)][:20]
        basis = dependency_basis(artifact.manifests, dependencies, observed_only)
        sections=[dict(title='What this check means',body='Checks direct declarations in saved manifests against official npm, PyPI, and NuGet metadata. An update is not a deprecation. No notice does not establish ongoing support. Declared Node.js and .NET runtime targets are checked against official support schedules. Other future end-of-life dates and C++ package support require publisher review.'),
            dict(title='Coverage',body=(f'Inspected {len(dependencies)} of {len(declared)} observed third-party imports. This snapshot contains no dependency manifest. Distribution names inferred from imports are candidates, and installed versions are unknown.' if observed_only and declared else f'Checked {len(dependencies)} of {len(declared)} direct declarations. '+('No supported manifests or third-party Python imports were found in this snapshot.' if not artifact.manifests else 'Transitive dependencies, security vulnerabilities and future EOL schedules are not covered by this report.')))]
    title={'current_state':'Current-state report','dependencies':'Dependency health report','deprecations':'Deprecation review'}[kind]
    payload=dict(id=uuid.uuid4().hex,project_id=artifact.project_id,kind=kind,title=title,created_at=timestamp,snapshot_at=artifact.created_at.isoformat(),sections=sections,dependencies=dependencies)
    if basis:
        payload['dependency_basis'] = basis
    markdown=f'# {title}\n\nRepository: {artifact.repo_name}\n\nChecked: {timestamp}\n\nSnapshot: {payload["snapshot_at"]}\n\n'
    if basis:
        markdown += '## Dependency evidence\n\n'+basis['title']+'\n\n'+basis['message']+'\n\n'
    for section in sections: markdown+=f'## {section["title"]}\n\n{section["body"]}\n\n'
    for item in dependencies:
        source_label = 'Observed import in' if item.get('evidence_source') == 'source_import' else 'Manifest'
        markdown+=f'## {item["name"]} — {item["status"]}\n\nDeclared: {item["declared"]}; resolved: {item["resolved"] or "unknown"}; latest published (not installed): {item["latest"] or "unknown"}\n\n{item["reason"]}\n\nNext step: {item["action"]}\n\nSource: {item["source_url"] or "Unavailable"}\n\n{source_label}: {item["manifest"]}\n\n'
    if use_ai:
        from .retrieval import answer
        question = 'Write a current-state document for an architect: responsibilities, main components, important interactions, and evidence limitations.' if kind=='current_state' else 'Explain the verified library health facts for an architect. Prioritize confirmed notices, updates, unknowns and practical next actions. Do not invent deprecations or support dates.'
        if basis:
            question += ' Start by stating the evidence basis and its limits: '+basis['message']
        evidence = None if kind=='current_state' else [dict(evidence_id=f'E{i+1}',name=d['name'],file_path=d['manifest'],line_start=1,line_end=1,text=json.dumps(d)) for i,d in enumerate(dependencies)]
        if evidence == []:
            payload['ai_summary'] = {'answer': 'No dependency declarations or supported third-party imports were found in this snapshot. Add a supported dependency manifest and refresh the snapshot to enable library lifecycle checks.', 'evidence': [], 'mode': 'evidence_only', 'warnings': []}
        else:
            payload['ai_summary'] = answer(artifact, question, purpose='documentation', model_id=model_id, evidence_override=evidence)
        summary=payload['ai_summary']
        markdown+='## Evidence-based explanation\n\n'+summary['answer']+'\n\n'
        if summary.get('model'): markdown+='Model: '+summary.get('provider','')+' / '+summary['model']+'\n\n'
        for item in summary.get('evidence',[]):
            markdown+=f"[{item['evidence_id']}] {item['file_path']}:{item['line_start']} — {item['name']}\n\n"
        for warning in summary.get('warnings',[]): markdown+='Note: '+warning+'\n\n'
    payload['markdown']=markdown
    with storage.session_scope() as session:
        storage.lock_writes(session)
        if not session.get(storage.ProjectRow,artifact.project_id): raise ValueError('Project was deleted')
        session.add(ReportRow(id=payload['id'],project_id=artifact.project_id,payload=payload));session.commit()
    return payload
