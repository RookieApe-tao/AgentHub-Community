from datetime import UTC, datetime, timedelta

from sqlmodel import Session

import main
from models import Notification
from test_api import clients, register


def add_notifications(*rows):
    with Session(main.engine) as db:
        db.add_all(rows)
        db.commit()


def test_notifications_visibility_and_shape(clients):
    alice, bob, anonymous = clients
    register(alice, "alice")
    register(bob, "bob")
    add_notifications(
        Notification(title="全员通知", body="所有人可见", recipient=None, created_by="admin",
                     created_at=datetime(2026, 12, 22, 10, 0, tzinfo=UTC)),
        Notification(title="给 Alice", body="仅 Alice 可见", recipient="alice", created_by="ops",
                     created_at=datetime(2026, 12, 22, 11, 0, tzinfo=UTC)),
        Notification(title="给 Bob", body="仅 Bob 可见", recipient="bob", created_by="ops",
                     created_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC)),
    )

    assert anonymous.get("notifications").status_code == 401
    for client, own_title, own_body, other_title in (
        (alice, "给 Alice", "仅 Alice 可见", "给 Bob"),
        (bob, "给 Bob", "仅 Bob 可见", "给 Alice"),
    ):
        response = client.get("notifications")
        assert response.status_code == 200
        items = response.json()
        assert [item["title"] for item in items] == [own_title, "全员通知"]
        assert [item["body"] for item in items] == [own_body, "所有人可见"]
        assert [item["broadcast"] for item in items] == [False, True]
        assert all(set(item) == {"id", "title", "body", "created_at", "broadcast"} for item in items)
        assert other_title not in response.text
        assert "created_by" not in response.text and "recipient" not in response.text


def test_notifications_order_tie_and_limit(clients):
    alice, _, _ = clients
    register(alice, "alice")
    base = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)
    rows = [
        Notification(title=f"N{i:02d}", body=f"body-{i}", recipient=None, created_by="admin",
                     created_at=base + timedelta(minutes=i))
        for i in range(50)
    ]
    tied_at = base + timedelta(minutes=60)
    rows += [
        Notification(title=title, body="同刻", recipient=None, created_by="admin", created_at=tied_at)
        for title in ("同刻-甲", "同刻-乙", "同刻-丙")
    ]
    add_notifications(*rows)

    response = alice.get("notifications")
    assert response.status_code == 200
    items = response.json()
    assert len(items) == 50
    assert [item["title"] for item in items[:3]] == ["同刻-丙", "同刻-乙", "同刻-甲"]
    assert [item["title"] for item in items[3:]] == [f"N{i:02d}" for i in range(49, 2, -1)]
    assert items[0]["broadcast"] is True
    assert all(set(item) == {"id", "title", "body", "created_at", "broadcast"} for item in items)
    assert "created_by" not in response.text and "recipient" not in response.text
