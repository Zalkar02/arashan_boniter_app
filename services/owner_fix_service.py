"""Замена хозяина у связей, которые сервер не принял: хозяина там уже нет.

Обычно это дубль владельца, удалённый на сервере. Связь ещё не дошла до
сервера, поэтому её можно просто исправить: истории на сервере у неё нет.
"""
from db.models import Owner, Sheep, User, utcnow_naive
from services.owner_search_service import _norm


def _same_name_owner(session, user):
    """Живой владелец с тем же ФИО: вероятная замена удалённому дублю."""
    name = _norm(getattr(user, "name", "") or "")
    if not name:
        return None
    candidates = (
        session.query(User)
        .filter(User.is_deleted.is_(False), User.id != user.id, User.remote_id.isnot(None))
        .all()
    )
    matches = [candidate for candidate in candidates if _norm(candidate.name or "") == name]
    return matches[0] if len(matches) == 1 else None


def missing_owner_rows(session, link_ids):
    """Строки для окна выбора хозяина; уже исправленные или удалённые связи пропускаются."""
    rows = []
    for link_id in link_ids:
        link = session.query(Owner).filter_by(id=link_id).first()
        if link is None or link.is_deleted or link.remote_id or link.synced:
            continue
        sheep = session.query(Sheep).filter_by(id=link.sheep_id).first()
        old_owner = session.query(User).filter_by(id=link.owner_id).first()
        suggested = _same_name_owner(session, old_owner) if old_owner is not None else None
        rows.append({
            "link_id": link.id,
            "sheep_idn": getattr(sheep, "id_n", None) or "",
            "sheep_nick": getattr(sheep, "nick", None) or "",
            "old_owner_id": link.owner_id,
            "old_owner_name": getattr(old_owner, "name", None) or f"№{link.owner_id}",
            "suggested_owner_id": getattr(suggested, "id", None),
        })
    return rows


def reassign_owner_links(session, new_owner_by_link):
    """{id связи: id нового хозяина}. Вернуть число исправленных связей."""
    changed = 0
    for link_id, owner_id in new_owner_by_link.items():
        if not owner_id:
            continue
        link = session.query(Owner).filter_by(id=link_id).first()
        if link is None or link.remote_id:
            continue
        now = utcnow_naive()
        link.owner_id = owner_id
        link.updated_at = now
        link.synced = False
        sheep = session.query(Sheep).filter_by(id=link.sheep_id).first()
        if sheep is not None and link.owner_bool:
            # хозяин овцы на сервере выставится по связи; здесь — для списков и печати
            sheep.owner_id = owner_id
        changed += 1
    session.commit()
    return changed
