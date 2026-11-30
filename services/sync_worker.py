from PyQt5.QtCore import QThread, pyqtSignal

from services.db_service import release_pending_changes
from sync.sync import SyncCancelled, run_owner_sync, run_sync


DATABASE_LOCKED_MESSAGE = (
    "База данных занята другой операцией: идёт другая синхронизация "
    "или приложение открыто второй раз.\n"
    "Дождитесь её окончания или закройте лишнее окно Арашан и повторите."
)


def describe_sync_error(exc):
    text = str(exc)
    if "database is locked" in text:
        return DATABASE_LOCKED_MESSAGE
    return text


class SyncWorker(QThread):
    finished_ok = pyqtSignal()
    cancelled = pyqtSignal()
    failed = pyqtSignal(str)
    progress = pyqtSignal(str, str, int, int, str)

    def __init__(self, parent=None, owner_id=None):
        super().__init__(parent)
        self.owner_id = owner_id
        self._stop_requested = False
        # записи, которые сервер отклонил; синхронизация остального прошла
        self.rejected = []

    def start(self, *args, **kwargs):
        # выполняется в потоке окна, где живёт общая сессия
        release_pending_changes()
        super().start(*args, **kwargs)

    def stop(self):
        self._stop_requested = True

    def _should_stop(self):
        return self._stop_requested

    def _emit_progress(self, stage, model_name, current, total, message):
        self.progress.emit(stage, model_name, current, total, message)

    def run(self):
        try:
            if self.owner_id is None:
                ok = run_sync(progress_cb=self._emit_progress, should_stop=self._should_stop)
            else:
                ok = run_owner_sync(self.owner_id, progress_cb=self._emit_progress, should_stop=self._should_stop)
            self.rejected = list(getattr(ok, "rejected", None) or [])
            if not ok:
                self.failed.emit("Синхронизация завершилась с ошибками. last_sync.txt не обновлен.")
                return
        except SyncCancelled:
            self.cancelled.emit()
            return
        except Exception as exc:
            self.failed.emit(describe_sync_error(exc))
            return
        self.finished_ok.emit()


def _rejected_text(entry):
    return entry.get("text", "") if isinstance(entry, dict) else str(entry)


def missing_owner_link_ids(rejected):
    """Связи, у которых хозяина нет на сервере: их можно исправить в окне выбора хозяина."""
    return [
        entry["missing_owner_link_id"]
        for entry in rejected or []
        if isinstance(entry, dict) and entry.get("missing_owner_link_id")
    ]


def rejected_summary(rejected, limit=5):
    """Текст для окна: что не отправлено и что делать."""
    if not rejected:
        return ""
    lines = [_rejected_text(entry) for entry in rejected[:limit]]
    if len(rejected) > limit:
        lines.append(f"…и ещё {len(rejected) - limit}")
    return (
        f"Сервер не принял записей: {len(rejected)}. Они сохранены на компьютере, "
        "остальное синхронизировано.\n\n" + "\n".join(lines)
    )
