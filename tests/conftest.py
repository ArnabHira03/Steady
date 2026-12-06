import pytest

from todo_app import db

TODAY = "2026-01-15"
TOMORROW = "2026-01-16"


@pytest.fixture
def db_file(tmp_path, monkeypatch):
    path = tmp_path / "todo.db"
    monkeypatch.setenv("EWW_TODO_DB", str(path))
    return path


@pytest.fixture
def conn(db_file):
    connection = db.connect(db_file)
    yield connection
    connection.close()


@pytest.fixture
def today():
    return TODAY


@pytest.fixture
def tomorrow():
    return TOMORROW
