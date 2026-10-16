from repo_intelligence.analyzer import RepositoryAnalyzer


def test_cpp_and_csharp_source_graph(tmp_path):
    (tmp_path/'main.cpp').write_text('#include <iostream>\nint helper() { return 2; }\nint main() { return helper(); }\n')
    (tmp_path/'App.cs').write_text('using System;\nclass App { static int Helper() { return 3; } public static int Main() { return Helper(); } }')
    artifact=RepositoryAnalyzer().analyze(tmp_path,'mixed')
    assert {f.language for f in artifact.files}=={'cpp','csharp'}
    functions={fn.id:fn for fn in artifact.functions}
    calls=[(functions[e.source].qualified_name,functions[e.target].qualified_name) for e in artifact.edges if e.type=='CALLS']
    assert ('main','helper') in calls
    assert ('App.Main','App.Helper') in calls
    assert all(fn.code and fn.line_start>0 for fn in artifact.functions)
    assert not artifact.analysis_warnings
