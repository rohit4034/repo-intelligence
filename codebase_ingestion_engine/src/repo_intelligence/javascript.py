from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

SUFFIXES = {'.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.mts', '.cts'}


def parse_javascript(root: Path, ignored: set[str]) -> list[dict]:
    inputs = []
    for directory, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name not in ignored]
        for name in files:
            path = Path(directory) / name
            if path.suffix in SUFFIXES and not path.is_symlink():
                inputs.append({'absolute': str(path), 'path': path.relative_to(root).as_posix()})
    if not inputs:
        return []
    parser = Path(__file__).resolve().parents[3] / 'parsers' / 'javascript' / 'parse.cjs'
    # Installed backend packages can configure the trusted parser location explicitly.
    parser = Path(os.environ.get('JAVASCRIPT_PARSER_PATH', str(parser)))
    node = os.environ.get('NODE_BINARY') or shutil.which('node')
    if not node or not parser.exists():
        raise ValueError('JavaScript analysis is not configured on this server. Install the JavaScript parser and Node.js.')
    try:
        result = subprocess.run([node, str(parser)], input=json.dumps(inputs), capture_output=True,
                                text=True, timeout=90, check=True)
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise ValueError('JavaScript parsing timed out. Try a smaller repository.') from None
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        raise ValueError('The JavaScript parser could not analyze this repository. Check the server parser installation.') from None
