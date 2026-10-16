"""Fetch pinned public source; never install dependencies or execute repository code."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

suite = json.loads((Path(__file__).resolve().parents[1]/'evals/repositories.json').read_text())
root = Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix='eval-git-home-') as directory:
    env = {key:os.environ[key] for key in ('PATH','LANG','SSL_CERT_FILE','SSL_CERT_DIR') if key in os.environ}
    env.update(HOME=directory, XDG_CONFIG_HOME=directory, GIT_CONFIG_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0')
    for repo in suite['repositories']:
        if not re.fullmatch(r'[a-zA-Z0-9_-]+',repo['name']) or not re.fullmatch(r'[a-f0-9]{40}',repo['commit']):
            raise ValueError('Invalid pinned source')
        from urllib.parse import urlsplit
        url = urlsplit(repo['url'])
        if url.scheme != 'https' or url.netloc != 'github.com' or url.query or url.fragment:
            raise ValueError('Expected public GitHub URL')
        destination = root/repo['name']
        git = ['git','-c','credential.helper=','-c','core.hooksPath=/dev/null','-c','http.followRedirects=false']
        if destination.exists():
            raise FileExistsError(destination)
        subprocess.run([*git,'init',str(destination)],env=env,check=True,stdout=subprocess.DEVNULL)
        subprocess.run([*git,'-C',str(destination),'fetch','--depth','1',repo['url']+'.git',repo['commit']],env=env,check=True,timeout=120)
        subprocess.run([*git,'-C',str(destination),'checkout','--detach','FETCH_HEAD'],env=env,check=True,timeout=30)
