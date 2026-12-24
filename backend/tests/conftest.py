"""A throwaway Postgres for the tests. Set LFD_TEST_DATABASE_URL to use a server that is already running."""

import os
import secrets
import sys
import tempfile
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from lfd import db  # noqa: E402
from lfd.agent import Agent  # noqa: E402
from lfd.config import Settings  # noqa: E402
from lfd.worker import Worker  # noqa: E402


@pytest.fixture(scope="session")
def server_url():
    url = os.environ.get("LFD_TEST_DATABASE_URL")
    if url:
        yield url
        return
    import pgserver

    server = pgserver.get_server(tempfile.mkdtemp(prefix="lfd-pg-"), cleanup_mode="delete")
    yield server.get_uri()
    server.cleanup()


@pytest.fixture(scope="module")
def url(server_url):
    """Each test module gets its own database, so workers never take each other's jobs."""
    name = f"t_{secrets.token_hex(5)}"
    with psycopg.connect(server_url, autocommit=True) as admin:
        admin.execute(f"create database {name}")
    fresh = server_url.rsplit("/", 1)[0] + "/" + name
    db.init(fresh)
    yield fresh
    with psycopg.connect(server_url, autocommit=True) as admin:
        admin.execute(f"drop database {name} with (force)")


@pytest.fixture
def conn(url):
    with db.connect(url) as c:
        yield c


@pytest.fixture
def settings(url):
    return Settings(database_url=url)


@pytest.fixture
def agent(settings):
    return Agent(settings)


@pytest.fixture
def worker(url, agent):
    w = Worker(url, agent)
    yield w
    w.close()
