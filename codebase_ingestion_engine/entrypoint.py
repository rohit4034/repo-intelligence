"""Load bind-mounted secret env file, then exec uvicorn.

Dokploy runs `docker compose` inside its own container, so host-path
`env_file:` entries are silently skipped. Bind-mount sources are resolved
by the Docker daemon on the host, so secrets arrive as a mounted file at
/run/secrets/repo-intelligence.env instead. Existing environment values
win, except CHANGE_ME placeholders from the Dokploy env tab, which are
treated as unset. Only key names are logged, never values.
"""
import os
import pathlib
import sys

SECRET_FILE = pathlib.Path(os.environ.get("REPO_INTELLIGENCE_SECRET_FILE", "/run/secrets/repo-intelligence.env"))


def load_secret_file(path=SECRET_FILE, environ=None):
    environ = os.environ if environ is None else environ
    if not path.is_file():
        return []
    loaded = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if not key or not value:
            continue
        current = environ.get(key, "")
        if current and "CHANGE_ME" not in current:
            continue
        environ[key] = value
        loaded.append(key)
    return loaded


def main():
    loaded = load_secret_file()
    if loaded:
        print(f"entrypoint: loaded secret keys: {', '.join(sorted(loaded))}", flush=True)
    os.execv(sys.executable, [sys.executable, "-m", "uvicorn", "repo_intelligence.api:app",
                              "--host", "0.0.0.0", "--port", "8000"])


if __name__ == "__main__":
    main()
