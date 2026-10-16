"""Keep every test, including provider initialization, off the workspace database."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from repo_intelligence import storage

@pytest.fixture(autouse=True)
def isolated_storage(tmp_path,monkeypatch):
    engine=create_engine('sqlite:///'+str(tmp_path/'isolated.db'))
    monkeypatch.setattr(storage,'engine',engine)
    monkeypatch.setattr(storage,'SessionLocal',sessionmaker(bind=engine,expire_on_commit=False))
    yield
    engine.dispose()
