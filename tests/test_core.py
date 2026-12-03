from teamsynq.projects import normalize_remote
from teamsynq.summary import summarize

def test_remote_normalization():
    assert normalize_remote("https://github.com/Owner/Repo.git/") == "github.com/owner/repo"

def test_summary():
    import json
    s=summarize(json.dumps({"type":"user","message":{"content":[{"type":"text","text":"hello"}]}}))
    assert s["request_count"] == 1 and s["first_request"] == "hello"
