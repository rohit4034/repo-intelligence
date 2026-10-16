from repo_intelligence import tech_stack
from repo_intelligence.reports import collect_manifests, dependency_basis


def test_source_backed_stack_and_extensible_rules(monkeypatch):
    artifact={'files':[{'path':'main.py','language':'python','imports':['google.genai.types','tenacity.retry']}],
              'manifests':[{'path':'web/package.json','dependencies':[{'name':'react','ecosystem':'npm','declared':'^19','resolved':''}]}]}
    stack=tech_stack.detect_tech_stack(artifact)
    items={item['name']:item for item in stack['items']}
    assert {'Python','Google Gen AI SDK','Tenacity','React'}<=items.keys()
    assert items['Google Gen AI SDK']['versions']==[]
    assert items['React']['versions']==['^19'] and items['React']['basis']=='declared'
    assert items['Tenacity']['evidence'][0]['file_path']=='main.py'
    old=tech_stack.catalog()
    monkeypatch.setattr(tech_stack,'catalog',lambda:old+[dict(id='new',name='New Engine',category='tooling',packages=['new-engine'],imports=['new_engine'])])
    artifact['files'][0]['imports'].append('new_engine.parse')
    assert any(item['name']=='New Engine' for item in tech_stack.detect_tech_stack(artifact)['items'])


def test_dependency_transparency_distinguishes_missing_and_unrecorded_files(tmp_path):
    (tmp_path/'requirements-dev.txt').write_text('tenacity==8.2.1\n')
    (tmp_path/'uv.lock').write_text('version = 1\n')
    manifests=collect_manifests(tmp_path)
    assert manifests[0]['path']=='requirements-dev.txt'
    assert manifests[0]['lockfiles']==['uv.lock']
    known=dependency_basis(manifests,[{'resolved':'8.2.1'}],False)
    assert known['lockfile_status']=='found' and known['exact_versions']==1
    missing=dependency_basis([],[],True)
    assert 'source imports' in missing['message'] and 'local files may differ' in missing['message']
    legacy=dependency_basis([{'path':'package.json','dependencies':[]}],[{'resolved':''}],False)
    assert legacy['lockfile_status']=='not_recorded'
    assert 'not recorded' in legacy['message'] and 'No supported lockfile was found' not in legacy['message']
