"""Окно выбора нового хозяина для связей, которые сервер не принял."""
import os
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication

from db.models import Owner, Sheep, User, init_db
from owner_fix_dialog import OwnerFixDialog
from services.owner_fix_service import missing_owner_rows, reassign_owner_links


@pytest.fixture()
def data():
    tmp = tempfile.TemporaryDirectory()
    s = init_db(os.path.join(tmp.name, "t.db"))
    gone = User(name="Жамангулов Адилет Рашидович", username="dup", remote_id=636, synced=True, is_deleted=True)
    alive = User(name="Жамангулов  Адилет Рашидович", username="real", remote_id=942, synced=True, phone="0700")
    other = User(name="Другой хозяин", username="other", remote_id=5, synced=True)
    s.add_all([gone, alive, other])
    s.flush()
    sheep = Sheep(id_n="996000000000001", nick="Ак", remote_id=1, synced=True, owner_id=gone.id)
    s.add(sheep)
    s.flush()
    link = Owner(sheep_id=sheep.id, owner_id=gone.id, owner_bool=True, synced=False)
    sent = Owner(sheep_id=sheep.id, owner_id=other.id, owner_bool=False, synced=True, remote_id=99)
    s.add_all([link, sent])
    s.commit()
    yield s, gone, alive, other, sheep, link, sent
    engine = s.get_bind()
    s.close()
    engine.dispose()
    tmp.cleanup()


def test_rows_suggest_owner_with_same_name(data):
    s, gone, alive, other, sheep, link, sent = data
    rows = missing_owner_rows(s, [link.id, sent.id])
    assert len(rows) == 1
    assert rows[0]["sheep_idn"] == "996000000000001"
    assert rows[0]["old_owner_name"] == "Жамангулов Адилет Рашидович"
    assert rows[0]["suggested_owner_id"] == alive.id


def test_reassign_updates_link_and_sheep(data):
    s, gone, alive, other, sheep, link, sent = data
    assert reassign_owner_links(s, {link.id: alive.id, sent.id: other.id}) == 1
    s.refresh(link)
    s.refresh(sheep)
    s.refresh(sent)
    assert link.owner_id == alive.id and not link.synced
    assert sheep.owner_id == alive.id
    assert sent.owner_id == other.id  # уже на сервере — не трогаем


def test_dialog_preselects_and_saves(data):
    app = QApplication.instance() or QApplication([])
    s, gone, alive, other, sheep, link, sent = data
    dialog = OwnerFixDialog(s, [link.id])
    assert dialog.selection() == {link.id: alive.id}
    dialog.save()
    assert dialog.saved_count == 1
    s.refresh(link)
    assert link.owner_id == alive.id
    dialog.deleteLater()


def test_dialog_ignores_text_that_is_not_an_owner(data):
    app = QApplication.instance() or QApplication([])
    s, gone, alive, other, sheep, link, sent = data
    dialog = OwnerFixDialog(s, [link.id])
    dialog.combos[0].setEditText("кто-то")
    assert dialog.selection() == {link.id: None}
    dialog.deleteLater()
