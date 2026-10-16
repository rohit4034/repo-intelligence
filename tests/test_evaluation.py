import math
import pytest
from repo_intelligence.evaluation import JudgeDecision, calibrate, judge_answer


def decision(verdict='supported', confidence=.95):
    other = (1-confidence)/2
    return {'verdict':verdict, 'probabilities':{key:confidence if key==verdict else other for key in ['supported','unsupported','insufficient']}}


@pytest.mark.parametrize('payload', [
    {'verdict':'supported','probabilities':{'supported':1}},
    {'verdict':'supported','probabilities':{'supported':.1,'unsupported':.8,'insufficient':.1}},
    {'verdict':'supported','probabilities':{'supported':math.nan,'unsupported':0,'insufficient':0}},
    {'verdict':'supported','probabilities':{'supported':1,'unsupported':1,'insufficient':1}},
])
def test_invalid_judgments_never_pass(payload):
    with pytest.raises(ValueError):
        JudgeDecision.model_validate(payload)


def records(count=100, wrong=False):
    return [{'case_id':str(i),'split':'calibration','workload':'source_faithfulness','expected_label':'supported',
             'fast':decision('unsupported' if wrong else 'supported'), 'strong':decision()} for i in range(count)]


def test_calibration_requires_local_labels_and_falls_back_when_fast_is_wrong():
    assert calibrate(records(99),'fast','strong')['threshold'] is None
    policy = calibrate(records(),'fast','strong')
    assert policy['threshold'] == .95 and policy['lower_bound'] == 0
    assert calibrate(records(wrong=True),'fast','strong')['threshold'] is None
    duplicate = records()
    duplicate[-1]['case_id'] = '0'
    with pytest.raises(ValueError,match='unique'):
        calibrate(duplicate,'fast','strong')
    invalid_split = records()
    invalid_split[0]['split'] = 'heldout'
    with pytest.raises(ValueError,match='dedicated'):
        calibrate(invalid_split,'fast','strong')


def test_uncalibrated_gate_always_uses_strong_judge(monkeypatch):
    calls = []
    import json
    from repo_intelligence import providers
    class Provider:
        def __init__(self,*args,**kwargs):calls.append(kwargs['model_id'])
        def complete(self,messages):return {'content':json.dumps(decision())}
    monkeypatch.setattr(providers,'LiteLLMTextProvider',Provider)
    result = judge_answer('question',{'answer':'answer','evidence':[]},'strong','fast')
    assert calls == ['strong'] and not result['gate_calibrated']
    assert result['passed']


def test_low_confidence_or_invalid_fast_output_escalates_and_holdout_is_enforced(monkeypatch):
    calls=[]
    import json
    from repo_intelligence import providers
    class Provider:
        def __init__(self,*args,**kwargs):self.model=kwargs['model_id'];calls.append(self.model)
        def complete(self,messages):
            return {'content':json.dumps(decision(confidence=.7 if self.model=='fast' else .95))}
    monkeypatch.setattr(providers,'LiteLLMTextProvider',Provider)
    policy=calibrate(records(),'fast','strong')
    result=judge_answer('q',{'answer':'answer'},'strong','fast',policy,'heldout-case')
    assert calls==['fast','strong'] and result['escalated'] and result['passed']
    with pytest.raises(ValueError,match='held-out'):
        judge_answer('q',{},'strong','fast',policy,'0')


def test_python_syntax_skips_are_reported(tmp_path):
    from repo_intelligence.analyzer import RepositoryAnalyzer
    (tmp_path/'good.py').write_text('def main():\n    return 1\n')
    (tmp_path/'bad.py').write_text('def broken(:\n')
    artifact=RepositoryAnalyzer().analyze(tmp_path)
    assert any('bad.py:1' in warning for warning in artifact.analysis_warnings)
