from teamsynq.projects import normalize_remote
from teamsynq.summary import summarize

def test_remote_normalization():
    assert normalize_remote("https://github.com/Owner/Repo.git/") == "github.com/owner/repo"

def test_summary():
    import json
    s=summarize(json.dumps({"type":"user","message":{"content":[{"type":"text","text":"hello"}]}}))
    assert s["request_count"] == 1 and s["first_request"] == "hello"


def test_kit_includes_team_rules_for_claude(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "teamsynq_cli_test", Path(__file__).resolve().parents[1] / "scripts" / "teamsynq.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    kit = cli.write_kit("alex", "tok", "http://server:8710", "C:/Users/alex", ["C:/Users/alex/Team"],
                        data_dir=tmp_path, projects=[{"id": "web", "name": "Web app", "folder": "Web App"}])
    rules = (kit / "TEAM_RULES.md").read_text(encoding="utf-8")
    assert "`C:/Users/alex/Team`" in rules and "**Web app**: folder `Web App`" in rules
    assert "TEAM_RULES.md" in (kit / "README.md").read_text(encoding="utf-8")
    empty = cli.team_rules(["/Users/sam/Team"], [])
    assert "Not decided yet" in empty and "`/Users/sam/Team`" in empty
