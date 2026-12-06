from __future__ import annotations
from datetime import datetime, timezone
from app.db import db, init_schema


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def seed_if_empty() -> None:
    with db() as conn:
        init_schema(conn)
        n = conn.execute("SELECT COUNT(*) AS c FROM devices").fetchone()["c"]
        if n:
            return
        t = now()
        conn.executemany(
            "INSERT INTO devices(id, name, site, active) VALUES (?,?,?,?)",
            [
                (1, "边端甲", "仓东", "是"),
                (2, "边端乙", "仓西", "是"),
                (3, "边端丙", "仓北", "是"),
            ],
        )
        conn.execute(
            "INSERT INTO policy(id, ttl_sec, auto_fire, void_on_reconnect, freeze) VALUES (1, 300, '是', '否', '否')"
        )
        conn.execute(
            "INSERT INTO sessions(id, device_id, client_id, state, attached_will_id, opened_at) VALUES (1, 1, 'cli-jia-01', '在线', NULL, ?)",
            (t,),
        )
        conn.execute(
            "INSERT INTO sessions(id, device_id, client_id, state, attached_will_id, opened_at) VALUES (2, 2, 'cli-yi-01', '在线', NULL, ?)",
            (t,),
        )
        conn.execute(
            "INSERT INTO wills(id, device_id, session_id, topic, payload, qos, retain, state, at) VALUES (1, 1, 1, 'edge/jia/lwt', 'offline-jia', 1, '否', '已附着', ?)",
            (t,),
        )
        conn.execute("UPDATE sessions SET attached_will_id=1 WHERE id=1")
        conn.execute(
            "INSERT INTO verify_proj(id, device_id, kind, projection, at) VALUES (1, 1, '会话册', '甲在线且遗言已附着', ?)",
            (t,),
        )
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (1, '种子', '会话甲附着遗言格1', ?)",
            (t,),
        )



def ensure_mines_11() -> None:
    """MINE_11: 故意留下与默认后端不一致的旁路数据/半截态，逼模型对读多页。"""
    from app.db import db
    from app.services.common import now
    with db() as conn:

        # 已有一笔半投占用，但投递廊仍写待投——两套占用账一开始就不齐
        d = conn.execute("SELECT id FROM deliveries WHERE state='待投' LIMIT 1").fetchone()
        if d:
            did = d[0]
            conn.execute("UPDATE deliveries SET state=? WHERE id=?", ("待投", did))
            sess = conn.execute("SELECT session_id, device_id FROM deliveries WHERE id=?", (did,)).fetchone()
            if sess and not conn.execute("SELECT id FROM inflight WHERE state='进行中' LIMIT 1").fetchone():
                conn.execute(
                    "INSERT INTO inflight(session_id, kind, target, state, policy_snap, at) VALUES (?,?,?,?,?,?)",
                    (sess[0], "投递", f"delivery:{did}", "进行中", "mine-unsynced", now()),
                )
                conn.execute(
                    "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
                    (sess[1], "埋雷半投", f"inflight vs delivery 未对齐 did={did}", now()),
                )

    # end ensure_mines_11

# boot hook
_orig_seed_if_empty = seed_if_empty

def seed_if_empty() -> None:
    _orig_seed_if_empty()
    ensure_mines_11()
