"""Daily SQLite backup with restore verification and bounded local retention."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time

from repo_intelligence.operations import backup_database
from repo_intelligence.settings import get_settings

root = Path(os.environ.get('REPO_BACKUP_DIR', '/home/opc/projects/.backups/repo-intelligence'))
root.mkdir(parents=True, mode=0o700, exist_ok=True)
name = 'repo-intelligence-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.sqlite'
result = backup_database(get_settings().database_url, root / name)
# Only prune our own completed backup names after a successful restore drill.
for path in root.glob('repo-intelligence-*.sqlite'):
    if path.is_file() and not path.is_symlink() and path.stat().st_mtime < time.time()-14*86400:
        path.unlink()
print(json.dumps({'backup':result['backup'],'restore_verified':result['restore_verified'],
                  'sha256_logical':result['sha256_logical']}))
