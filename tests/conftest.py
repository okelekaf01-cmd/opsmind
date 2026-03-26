from __future__ import annotations

import pytest

from src.services.context_manager import ContextManager
from src.utils.database import ChatDatabase


@pytest.fixture
def db(tmp_path):
  return ChatDatabase(str(tmp_path / "opsmind.db"))


@pytest.fixture
def session_id(db: ChatDatabase):
  return db.create_session("测试会话")


@pytest.fixture
def cm(tmp_path):
  return ContextManager(db_path=str(tmp_path / "opsmind.db"))
