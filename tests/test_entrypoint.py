import importlib.util
import pathlib

SPEC = importlib.util.spec_from_file_location(
    "entrypoint", pathlib.Path(__file__).parents[1] / "codebase_ingestion_engine" / "entrypoint.py")
entrypoint = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(entrypoint)


def test_secret_file_fills_missing_and_placeholder_values(tmp_path):
    secret = tmp_path / "secrets.env"
    secret.write_text("RESEND_API_KEY=re_test\nBACKEND_API_KEY=real-key\n# comment\nEMPTY=\n")
    environ = {"BACKEND_API_KEY": "CHANGE_ME", "RESEND_API_KEY": "already-set"}
    loaded = entrypoint.load_secret_file(secret, environ)
    assert loaded == ["BACKEND_API_KEY"]
    assert environ["BACKEND_API_KEY"] == "real-key"
    assert environ["RESEND_API_KEY"] == "already-set"
    assert "EMPTY" not in environ


def test_missing_secret_file_is_noop(tmp_path):
    assert entrypoint.load_secret_file(tmp_path / "absent.env", {}) == []
