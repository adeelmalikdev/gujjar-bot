import pytest

from gujjarbot.store import Store


@pytest.fixture
def store(tmp_path):
    store = Store(str(tmp_path / "test.db"))
    yield store
    store.close()
