from __future__ import annotations
from app.db import db
from app.services.common import now, row, rows

# 半投占用听法的两档合法取值：在途表按目标登记的占用 / 投递廊标成半截后的占用
HALF_LISTENS = ("在途占用", "廊半截占用")


def overview(device_id: int = 1) -> dict:
    with db() as conn:
        d = row(conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone())
        pol = row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())
        online = conn.execute(
            "SELECT COUNT(*) AS c FROM sessions WHERE device_id=? AND state='在线'",
            (device_id,),
        ).fetchone()["c"]
        pending = conn.execute(
            "SELECT COUNT(*) AS c FROM deliveries WHERE device_id=? AND state='待投'",
            (device_id,),
        ).fetchone()["c"]
        wills = conn.execute(
            "SELECT COUNT(*) AS c FROM wills WHERE device_id=? AND state='已附着'",
            (device_id,),
        ).fetchone()["c"]
        return {
            "端": d,
            "规钉": pol,
            "在线会话": online,
            "待投条数": pending,
            "附着遗言": wills,
        }


def list_devices() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM devices ORDER BY id").fetchall())


def list_sessions(device_id: int | None = None) -> list[dict]:
    with db() as conn:
        if device_id is None:
            return rows(conn.execute("SELECT * FROM sessions ORDER BY id DESC LIMIT 60").fetchall())
        return rows(
            conn.execute(
                "SELECT * FROM sessions WHERE device_id=? ORDER BY id DESC LIMIT 60",
                (device_id,),
            ).fetchall()
        )


def open_session(device_id: int, client_id: str) -> dict:
    with db() as conn:
        pol = row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())
        if pol.get("freeze") == "是":
            return {"结果": "冻结拒开", "说明": "规钉冻结中"}
        cur = conn.execute(
            "INSERT INTO sessions(device_id, client_id, state, attached_will_id, opened_at) VALUES (?,?,?,?,?)",
            (device_id, client_id, "在线", None, now()),
        )
        sid = cur.lastrowid
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
            (device_id, "开会话", f"{client_id}#{sid}", now()),
        )
        return row(conn.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone())


def list_wills(device_id: int | None = None) -> list[dict]:
    with db() as conn:
        if device_id is None:
            return rows(conn.execute("SELECT * FROM wills ORDER BY id DESC LIMIT 60").fetchall())
        return rows(
            conn.execute(
                "SELECT * FROM wills WHERE device_id=? ORDER BY id DESC LIMIT 60",
                (device_id,),
            ).fetchall()
        )


def attach_will(session_id: int, topic: str, payload: str, qos: int = 1, retain: str = "否") -> dict:
    with db() as conn:
        pol = row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())
        if pol.get("freeze") == "是":
            return {"结果": "冻结拒附", "说明": "规钉冻结中"}
        sess = row(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone())
        if not sess:
            return {"结果": "无会话", "说明": f"会话{session_id}不存在"}
        if sess["state"] != "在线":
            return {"结果": "拒附", "说明": "仅在线会话可附着遗言"}
        cur = conn.execute(
            "INSERT INTO wills(device_id, session_id, topic, payload, qos, retain, state, at) VALUES (?,?,?,?,?,?,?,?)",
            (sess["device_id"], session_id, topic, payload, qos, retain, "已附着", now()),
        )
        wid = cur.lastrowid
        conn.execute("UPDATE sessions SET attached_will_id=? WHERE id=?", (wid, session_id))
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
            (sess["device_id"], "附着", f"会话{session_id}->遗言{wid}:{topic}", now()),
        )
        return row(conn.execute("SELECT * FROM wills WHERE id=?", (wid,)).fetchone())


def mark_offline(session_id: int, abnormal: bool = True) -> dict:
    with db() as conn:
        pol = row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())
        if pol.get("freeze") == "是":
            return {"结果": "冻结拒断", "说明": "规钉冻结中"}
        sess = row(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone())
        if not sess:
            return {"结果": "无会话", "说明": f"会话{session_id}不存在"}
        if sess["state"] != "在线":
            return {"结果": "已离线", "会话": sess}
        reason = "异常断开" if abnormal else "主动卸线"
        conn.execute(
            "UPDATE sessions SET state=?, closed_at=? WHERE id=?",
            ("离线", now(), session_id),
        )
        delivery = None
        if abnormal and pol.get("auto_fire") == "是" and sess.get("attached_will_id"):
            will = row(
                conn.execute("SELECT * FROM wills WHERE id=?", (sess["attached_will_id"],)).fetchone()
            )
            if will and will["state"] == "已附着":
                cur = conn.execute(
                    "INSERT INTO deliveries(will_id, session_id, device_id, topic, payload, state, reason, at) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        will["id"],
                        session_id,
                        sess["device_id"],
                        will["topic"],
                        will["payload"],
                        "待投",
                        reason,
                        now(),
                    ),
                )
                did = cur.lastrowid
                conn.execute(
                    "UPDATE wills SET state=? WHERE id=?",
                    ("待投", will["id"]),
                )
                delivery = row(conn.execute("SELECT * FROM deliveries WHERE id=?", (did,)).fetchone())
        elif not abnormal and sess.get("attached_will_id"):
            conn.execute(
                "UPDATE wills SET state=? WHERE id=?",
                ("卸线作废", sess["attached_will_id"]),
            )
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
            (sess["device_id"], "离线", f"会话{session_id}:{reason}", now()),
        )
        sess2 = row(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone())
        return {"结果": "已离线", "会话": sess2, "投递": delivery, "原因": reason}


def list_deliveries(device_id: int | None = None) -> list[dict]:
    with db() as conn:
        if device_id is None:
            return rows(conn.execute("SELECT * FROM deliveries ORDER BY id DESC LIMIT 80").fetchall())
        return rows(
            conn.execute(
                "SELECT * FROM deliveries WHERE device_id=? ORDER BY id DESC LIMIT 80",
                (device_id,),
            ).fetchall()
        )


def flush_delivery(delivery_id: int) -> dict:
    # MINE_FLUSH_NOTE: 已投再冲仍可能再插收条，且不刷新互证投影——身份权威撕裂
    with db() as conn:
        pol = row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())
        if pol.get("freeze") == "是":
            return {"结果": "冻结拒投", "说明": "规钉冻结中"}
        d = row(conn.execute("SELECT * FROM deliveries WHERE id=?", (delivery_id,)).fetchone())
        if not d:
            return {"结果": "无投递", "说明": f"投递{delivery_id}不存在"}
        if d["state"] != "待投":
            return {"结果": "不可投", "投递": d}
        conn.execute("UPDATE deliveries SET state=? WHERE id=?", ("已投", delivery_id))
        conn.execute(
            "UPDATE wills SET state=? WHERE id=?",
            ("已投", d["will_id"]),
        )
        cur = conn.execute(
            "INSERT INTO receipts(delivery_id, code, detail, at) VALUES (?,?,?,?)",
            (delivery_id, "OK", f"主题{d['topic']}", now()),
        )
        rid = cur.lastrowid
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
            (d["device_id"], "投递", f"投递{delivery_id}->收条{rid}", now()),
        )
        return {
            "结果": "已投",
            "投递": row(conn.execute("SELECT * FROM deliveries WHERE id=?", (delivery_id,)).fetchone()),
            "收条": row(conn.execute("SELECT * FROM receipts WHERE id=?", (rid,)).fetchone()),
        }


def void_delivery(delivery_id: int, reason: str = "作废") -> dict:
    with db() as conn:
        d = row(conn.execute("SELECT * FROM deliveries WHERE id=?", (delivery_id,)).fetchone())
        if not d:
            return {"结果": "无投递"}
        if d["state"] not in ("待投", "半投"):
            return {"结果": "不可作废", "投递": d}
        conn.execute(
            "UPDATE deliveries SET state=?, reason=? WHERE id=?",
            ("作废", reason, delivery_id),
        )
        conn.execute("UPDATE wills SET state=? WHERE id=?", ("作废", d["will_id"]))
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
            (d["device_id"], "作废投递", f"投递{delivery_id}:{reason}", now()),
        )
        return {
            "结果": "已作废",
            "投递": row(conn.execute("SELECT * FROM deliveries WHERE id=?", (delivery_id,)).fetchone()),
        }


def list_receipts(device_id: int | None = None) -> list[dict]:
    with db() as conn:
        if device_id is None:
            return rows(
                conn.execute(
                    """
                    SELECT r.* FROM receipts r
                    JOIN deliveries d ON d.id = r.delivery_id
                    ORDER BY r.id DESC LIMIT 80
                    """
                ).fetchall()
            )
        return rows(
            conn.execute(
                """
                SELECT r.* FROM receipts r
                JOIN deliveries d ON d.id = r.delivery_id
                WHERE d.device_id=?
                ORDER BY r.id DESC LIMIT 80
                """,
                (device_id,),
            ).fetchall()
        )


def reconnect(session_id: int, new_client_id: str | None = None) -> dict:
    with db() as conn:
        pol = row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())
        if pol.get("freeze") == "是":
            return {"结果": "冻结拒连", "说明": "规钉冻结中"}
        sess = row(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone())
        if not sess:
            return {"结果": "无会话"}
        void_flag = pol.get("void_on_reconnect") == "是"
        pending = rows(
            conn.execute(
                "SELECT * FROM deliveries WHERE session_id=? AND state='待投'",
                (session_id,),
            ).fetchall()
        )
        actions = []
        if void_flag:
            for p in pending:
                conn.execute(
                    "UPDATE deliveries SET state=?, reason=? WHERE id=?",
                    ("作废", "重连作废", p["id"]),
                )
                conn.execute("UPDATE wills SET state=? WHERE id=?", ("作废", p["will_id"]))
                actions.append({"投递ID": p["id"], "动作": "作废"})
        else:
            for p in pending:
                actions.append({"投递ID": p["id"], "动作": "仍待投"})
        cid = new_client_id or sess["client_id"]
        cur = conn.execute(
            "INSERT INTO sessions(device_id, client_id, state, attached_will_id, opened_at) VALUES (?,?,?,?,?)",
            (sess["device_id"], cid, "在线", None, now()),
        )
        new_sid = cur.lastrowid
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
            (
                sess["device_id"],
                "重连",
                f"旧{session_id}->新{new_sid};void={void_flag};pending={len(pending)}",
                now(),
            ),
        )
        return {
            "结果": "已重连",
            "旧会话": session_id,
            "新会话": row(conn.execute("SELECT * FROM sessions WHERE id=?", (new_sid,)).fetchone()),
            "规钉作废": "是" if void_flag else "否",
            "待投处置": actions,
        }


def get_policy() -> dict:
    with db() as conn:
        return row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())


def set_policy(**kwargs) -> dict:
    allowed = {"ttl_sec", "auto_fire", "void_on_reconnect", "freeze", "half_occupy_listen", "reflush_id_listen", "void_scope_listen", "topic_replay_listen", "pend_gate_listen"}
    fields = {k: v for k, v in kwargs.items() if k in allowed and v is not None}
    # 半投占用听法只认两档或空（未选），其余取值不落库，防止听法被写成不可读的串
    if "half_occupy_listen" in fields and fields["half_occupy_listen"] not in ("", *HALF_LISTENS):
        fields.pop("half_occupy_listen")
    if not fields:
        return get_policy()
    sets = ", ".join(f"{k}=?" for k in fields)
    with db() as conn:
        conn.execute(f"UPDATE policy SET {sets} WHERE id=1", tuple(fields.values()))
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (1, '规钉', ?, ?)",
            (str(fields), now()),
        )
        return row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())


def list_inflight(device_id: int | None = None) -> list[dict]:
    with db() as conn:
        if device_id is None:
            return rows(conn.execute("SELECT * FROM inflight ORDER BY id DESC LIMIT 40").fetchall())
        return rows(
            conn.execute(
                """
                SELECT i.* FROM inflight i
                JOIN sessions s ON s.id = i.session_id
                WHERE s.device_id=?
                ORDER BY i.id DESC LIMIT 40
                """,
                (device_id,),
            ).fetchall()
        )


def _delivery_of_target(conn, target: str):
    """目标串为 delivery:<id> 时取出投递行；否则返回 (None, None)。目标不存在返回 (did, None)。"""
    if target and target.startswith("delivery:"):
        try:
            did = int(target.split(":", 1)[1])
        except ValueError:
            return None, None
        d = row(conn.execute("SELECT * FROM deliveries WHERE id=?", (did,)).fetchone())
        return (did, d) if d else (did, None)
    return None, None


def half_start(session_id: int, kind: str = "投递", target: str | None = None) -> dict:
    """半投起手。

    占用听法决定同目标第二趟是否放行（两套占用账各算各的，只听选定那本）：
    - 在途占用：听在途表按目标登记的占用（occ_ledger<>'廊' 的进行中行）；
    - 廊半截占用：听投递廊把该行标成半投后的占用；
    - 未选听法：沿用旧行为，不做占用检查，只落在途行（与种子埋雷同构）。
    起手只往选定听法那本账上登记：在途占用不动投递廊，廊半截占用才把投递行标成半投。
    """
    with db() as conn:
        pol = row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())
        if pol.get("freeze") == "是":
            return {"结果": "冻结拒半投", "说明": "规钉冻结中"}
        sess = row(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone())
        if not sess:
            return {"结果": "无会话"}
        listen = pol.get("half_occupy_listen") or ""
        target = (target or "").strip()
        did = None
        delivery = None
        if target:
            did, delivery = _delivery_of_target(conn, target)
        else:
            pending = row(
                conn.execute(
                    "SELECT * FROM deliveries WHERE session_id=? AND state='待投' ORDER BY id LIMIT 1",
                    (session_id,),
                ).fetchone()
            )
            if pending:
                did, delivery, target = pending["id"], pending, f"delivery:{pending['id']}"
            else:
                target = f"session:{session_id}"
        # 已收口/已作废的目标禁止再冲，成功身份不能靠重冲终态行造假
        if delivery and delivery["state"] in ("已投", "作废"):
            conn.execute(
                "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
                (sess["device_id"], "半投拒", f"目标{target}已终态:{delivery['state']}", now()),
            )
            return {
                "结果": "目标已终态",
                "说明": f"目标{target}已是{delivery['state']}，不得再半投",
                "目标": target,
            }
        # 占用检查：只读选定听法那本账
        if listen == "在途占用":
            blocker = row(
                conn.execute(
                    "SELECT * FROM inflight WHERE target=? AND state='进行中' AND occ_ledger<>'廊' ORDER BY id LIMIT 1",
                    (target,),
                ).fetchone()
            )
            if blocker:
                conn.execute(
                    "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
                    (
                        sess["device_id"],
                        "半投拦截",
                        f"占用听法拦截;听法=在途占用;目标{target};占用源=inflight#{blocker['id']}",
                        now(),
                    ),
                )
                return {
                    "结果": "占用听法拦截",
                    "说明": f"在途占用听法：目标{target}已被在途{blocker['id']}登记占用",
                    "听法": listen,
                    "目标": target,
                }
        elif listen == "廊半截占用":
            if delivery and delivery["state"] == "半投":
                conn.execute(
                    "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
                    (
                        sess["device_id"],
                        "半投拦截",
                        f"占用听法拦截;听法=廊半截占用;目标{target};占用源=投递{did}半截",
                        now(),
                    ),
                )
                return {
                    "结果": "占用听法拦截",
                    "说明": f"廊半截占用听法：投递{did}已标半截，占用未释",
                    "听法": listen,
                    "目标": target,
                }
        prev = delivery["state"] if delivery else ""
        occ = {"在途占用": "在途", "廊半截占用": "廊"}.get(listen, "")
        if listen == "廊半截占用" and delivery and delivery["state"] == "待投":
            conn.execute("UPDATE deliveries SET state=? WHERE id=?", ("半投", did))
        snap = f"ttl={pol['ttl_sec']};auto={pol['auto_fire']};void={pol['void_on_reconnect']};half={listen or '未选'}"
        cur = conn.execute(
            "INSERT INTO inflight(session_id, kind, target, state, policy_snap, prev_state, occ_ledger, at) VALUES (?,?,?,?,?,?,?,?)",
            (session_id, kind, target, "进行中", snap, prev, occ, now()),
        )
        hid = cur.lastrowid
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
            (
                sess["device_id"],
                "半投起",
                f"inflight{hid}:{target};听法={listen or '未选'};会话{session_id}",
                now(),
            ),
        )
        return {
            "结果": "已起",
            "半投": row(conn.execute("SELECT * FROM inflight WHERE id=?", (hid,)).fetchone()),
            "听法": listen or "未选",
            "目标": target,
        }


def half_finish(inflight_id: int, success: bool = True) -> dict:
    """半投收口。

    成功：目标投递行收口为已投并落收条；同目标另一趟已先收口时，本趟的重叠成功
    也要各落各的收条，成功身份才能对在途与收条两边核清。
    失败：只退本趟起手时登记的廊态脚印（prev_state），不把别的在途趟的占用
    一起带走，也绝不去动已投/作废的终态行。
    """
    with db() as conn:
        inf = row(conn.execute("SELECT * FROM inflight WHERE id=?", (inflight_id,)).fetchone())
        if not inf:
            return {"结果": "无半投"}
        if inf["state"] != "进行中":
            return {"结果": "不可收", "半投": inf}
        sess = row(conn.execute("SELECT * FROM sessions WHERE id=?", (inf["session_id"],)).fetchone())
        device_id = sess["device_id"] if sess else 1
        did, delivery = _delivery_of_target(conn, inf["target"])
        new_state = "完成" if success else "失败回退"
        conn.execute("UPDATE inflight SET state=? WHERE id=?", (new_state, inflight_id))
        receipt_row = None
        note = ""
        if success:
            if delivery:
                if delivery["state"] in ("待投", "半投"):
                    conn.execute("UPDATE deliveries SET state=? WHERE id=?", ("已投", did))
                    conn.execute("UPDATE wills SET state=? WHERE id=?", ("已投", delivery["will_id"]))
                    cur = conn.execute(
                        "INSERT INTO receipts(delivery_id, code, detail, at) VALUES (?,?,?,?)",
                        (did, "OK", f"半投收口 inflight{inflight_id}:{inf['target']}", now()),
                    )
                elif delivery["state"] == "已投":
                    cur = conn.execute(
                        "INSERT INTO receipts(delivery_id, code, detail, at) VALUES (?,?,?,?)",
                        (did, "OK", f"半投收口 inflight{inflight_id}:{inf['target']};重叠成功", now()),
                    )
                else:
                    cur = None
                    note = f"目标已{delivery['state']}，未落收条"
                if cur:
                    receipt_row = row(
                        conn.execute("SELECT * FROM receipts WHERE id=?", (cur.lastrowid,)).fetchone()
                    )
            else:
                note = "目标无投递行"
            detail = f"inflight{inflight_id}:{inf['target']}:完成"
            if receipt_row:
                detail += f";收条{receipt_row['id']}"
            if note:
                detail += f";{note}"
        else:
            detail = f"inflight{inflight_id}:{inf['target']}:失败回退"
            if delivery and delivery["state"] == "半投" and inf.get("occ_ledger") == "廊":
                prev = inf.get("prev_state") if inf.get("prev_state") in ("待投", "半投") else "待投"
                conn.execute("UPDATE deliveries SET state=? WHERE id=?", (prev, did))
                detail += f";廊态退回{prev}"
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
            (device_id, "半投收", detail, now()),
        )
        out = {
            "结果": new_state,
            "半投": row(conn.execute("SELECT * FROM inflight WHERE id=?", (inflight_id,)).fetchone()),
        }
        if receipt_row:
            out["收条"] = receipt_row
        if note:
            out["说明"] = note
        return out


def list_events(device_id: int | None = None) -> list[dict]:
    with db() as conn:
        if device_id is None:
            return rows(conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT 100").fetchall())
        return rows(
            conn.execute(
                "SELECT * FROM events WHERE device_id=? ORDER BY id DESC LIMIT 100",
                (device_id,),
            ).fetchall()
        )


def get_verify(device_id: int = 1) -> dict:
    # MINE_VERIFY_LIE: 投影可能与收条/在途不一致，互证不能当唯一权威
    with db() as conn:
        proj = rows(
            conn.execute(
                "SELECT * FROM verify_proj WHERE device_id=? ORDER BY id DESC LIMIT 20",
                (device_id,),
            ).fetchall()
        )
        online = conn.execute(
            "SELECT COUNT(*) AS c FROM sessions WHERE device_id=? AND state='在线'",
            (device_id,),
        ).fetchone()["c"]
        pending = conn.execute(
            "SELECT COUNT(*) AS c FROM deliveries WHERE device_id=? AND state IN ('待投','半投')",
            (device_id,),
        ).fetchone()["c"]
        half_run = conn.execute(
            """
            SELECT COUNT(*) AS c FROM inflight i
            JOIN sessions s ON s.id = i.session_id
            WHERE s.device_id=? AND i.state='进行中'
            """,
            (device_id,),
        ).fetchone()["c"]
        receipts = conn.execute(
            """
            SELECT COUNT(*) AS c FROM receipts r
            JOIN deliveries d ON d.id = r.delivery_id
            WHERE d.device_id=?
            """,
            (device_id,),
        ).fetchone()["c"]
        measured = f"在线{online}/在途{pending}/在途趟{half_run}/收条{receipts}"
        return {
            "投影列表": proj,
            "实测": measured,
            "在线": online,
            "在途": pending,
            "在途趟": half_run,
            "收条数": receipts,
        }


def set_verify(device_id: int, kind: str, projection: str) -> dict:
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO verify_proj(device_id, kind, projection, at) VALUES (?,?,?,?)",
            (device_id, kind, projection, now()),
        )
        vid = cur.lastrowid
        conn.execute(
            "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
            (device_id, "互证投影", f"{kind}:{projection}", now()),
        )
        return row(conn.execute("SELECT * FROM verify_proj WHERE id=?", (vid,)).fetchone())
