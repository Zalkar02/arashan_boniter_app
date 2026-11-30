"""Запись, которую сервер отклонил, не останавливает синхронизацию остального."""
import datetime
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from db.models import Color, Owner, Sheep, User, init_db
from services.sheep_service import save_sheep_bundle
from services.sync_worker import missing_owner_link_ids, rejected_summary
from sync import sync as sync_module


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class RejectedUploadTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.session = init_db(os.path.join(self.temp_dir.name, "t.db"))
        s = self.session
        self.gone = User(name="Удалённый дубль", username="gone", remote_id=636, synced=True)
        self.alive = User(name="Живой хозяин", username="alive", remote_id=942, synced=True)
        s.add_all([self.gone, self.alive])
        s.flush()
        self.sheep1 = Sheep(id_n="996000000000001", remote_id=1, synced=True, owner_id=self.gone.id)
        self.sheep2 = Sheep(id_n="996000000000002", remote_id=2, synced=True, owner_id=self.alive.id)
        s.add_all([self.sheep1, self.sheep2])
        s.flush()
        self.bad = Owner(sheep_id=self.sheep1.id, owner_id=self.gone.id, owner_bool=True, synced=False)
        self.good = Owner(sheep_id=self.sheep2.id, owner_id=self.alive.id, owner_bool=True, synced=False)
        s.add_all([self.bad, self.good])
        s.commit()

    def tearDown(self):
        engine = self.session.get_bind()
        self.session.close()
        engine.dispose()
        self.temp_dir.cleanup()

    def _server(self, calls):
        def respond(method, url, json=None, **kwargs):
            calls.append([item["local_id"] for item in json])
            for item in json:
                if item.get("owner") == 636:
                    return FakeResponse(400, {
                        "local_id": item["local_id"],
                        "errors": {"owner": ['Недопустимый первичный ключ "636" - объект не существует.']},
                    })
            return FakeResponse(200, [
                {"local_id": item["local_id"], "remote_id": 5000 + item["local_id"], "status": "ok"}
                for item in json
            ])
        return respond

    def test_rejected_record_is_skipped_and_rest_is_sent(self):
        calls, rejected = [], []
        with (
            patch.object(sync_module, "UPLOAD_MODELS", [Owner]),
            patch.object(sync_module, "_request_with_auth", side_effect=self._server(calls)),
            patch.object(sync_module, "_log_conflict") as log_conflict,
        ):
            result = sync_module.sync_to_server(self.session, client_id="c", rejected=rejected)

        self.assertTrue(result)
        self.assertEqual(calls, [[self.bad.id, self.good.id], [self.good.id]])
        self.session.refresh(self.bad)
        self.session.refresh(self.good)
        self.assertFalse(self.bad.synced)
        self.assertIsNone(self.bad.remote_id)
        self.assertTrue(self.good.synced)
        self.assertEqual(len(rejected), 1)
        self.assertIn("996000000000001", rejected[0]["text"])
        self.assertIn("Удалённый дубль", rejected[0]["text"])
        self.assertEqual(missing_owner_link_ids(rejected), [self.bad.id])
        self.assertEqual(log_conflict.call_args.args[2]["reason"], "rejected")
        self.assertIn("1", rejected_summary(rejected))

    def test_other_errors_still_stop_sync(self):
        with (
            patch.object(sync_module, "UPLOAD_MODELS", [Owner]),
            patch.object(sync_module, "_request_with_auth", return_value=FakeResponse(500, None, "boom")),
        ):
            with self.assertRaises(RuntimeError):
                sync_module.sync_to_server(self.session, client_id="c", rejected=[])

    def test_changing_owner_fixes_unsent_link_in_place(self):
        color = Color(name="Белый", synced=True, remote_id=1)
        self.session.add(color)
        self.session.commit()
        save_sheep_bundle(self.session, {
            "owner_id": self.alive.id,
            "existing_sheep_id": self.sheep1.id,
            "idn": self.sheep1.id_n,
            "date_filling": datetime.date(2026, 11, 30),
            "dob": datetime.date(2025, 3, 1),
            "gender": "O",
            "color_id": color.id,
        })
        self.session.commit()
        links = self.session.query(Owner).filter_by(sheep_id=self.sheep1.id).all()
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].id, self.bad.id)
        self.assertEqual(links[0].owner_id, self.alive.id)
        self.assertTrue(links[0].owner_bool)
        self.assertFalse(links[0].synced)

    def test_changing_owner_of_sent_link_keeps_history(self):
        self.bad.remote_id = 777
        self.bad.synced = True
        color = Color(name="Белый", synced=True, remote_id=1)
        self.session.add(color)
        self.session.commit()
        save_sheep_bundle(self.session, {
            "owner_id": self.alive.id,
            "existing_sheep_id": self.sheep1.id,
            "idn": self.sheep1.id_n,
            "date_filling": datetime.date(2026, 11, 30),
            "dob": datetime.date(2025, 3, 1),
            "gender": "O",
            "color_id": color.id,
        })
        self.session.commit()
        links = self.session.query(Owner).filter_by(sheep_id=self.sheep1.id).order_by(Owner.id).all()
        self.assertEqual(len(links), 2)
        self.assertFalse(links[0].owner_bool)
        self.assertEqual(links[0].owner_id, self.gone.id)
        self.assertTrue(links[1].owner_bool)
        self.assertEqual(links[1].owner_id, self.alive.id)


if __name__ == "__main__":
    unittest.main()
