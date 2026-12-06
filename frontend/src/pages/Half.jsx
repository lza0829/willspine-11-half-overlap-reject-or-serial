import React, { useEffect, useState } from "react";
import { api } from "../api";
import { formatResult } from "../format";

export default function Half() {
  const [did, setDid] = useState(1);
  const [list, setList] = useState([]);
  const [sid, setSid] = useState(1);
  const [hid, setHid] = useState(1);
  const [tgt, setTgt] = useState("");
  const [msg, setMsg] = useState("");
  const load = async () => setList((await api.half(did)).列表 || []);
  useEffect(() => { load().catch(console.error); }, [did]);
  const start = async () => {
    const body = { 会话ID: sid, 种类: "投递" };
    if (tgt.trim()) body.目标 = tgt.trim();
    setMsg(formatResult(await api.halfStart(body)));
    await load();
  };
  const finish = async (ok) => {
    setMsg(formatResult(await api.halfFinish({ 半投ID: hid, 成功: ok })));
    await load();
  };
  return (
    <div>
      <h1>半投途</h1>
      <p className="lead">投递半截进行中会钉住当时规钉快照。收口成功落收条，失败则退回待投。同目标第二趟是否放行听规钉页的半投占用听法；目标框可抄第一趟的在途目标串（如 delivery:1），留空则自动取本会话首条待投。</p>
      <div className="row">
        <label>端ID<input type="number" value={did} onChange={(e) => setDid(+e.target.value || 1)} /></label>
        <label>会话ID<input type="number" value={sid} onChange={(e) => setSid(+e.target.value || 1)} /></label>
        <label>半投ID<input type="number" value={hid} onChange={(e) => setHid(+e.target.value || 1)} /></label>
        <label>目标<input value={tgt} onChange={(e) => setTgt(e.target.value)} placeholder="留空自动取待投" /></label>
        <button onClick={start}>起半投</button>
        <button onClick={() => finish(true)}>收成功</button>
        <button className="secondary" onClick={() => finish(false)}>收失败</button>
        <button className="secondary" onClick={load}>刷新</button>
      </div>
      <div className="panel">
        <table>
          <thead><tr><th>ID</th><th>会话</th><th>种类</th><th>目标</th><th>状态</th><th>占用账</th><th>规钉快照</th><th>时间</th></tr></thead>
          <tbody>
            {list.map((h) => (
              <tr key={h.id}>
                <td>{h.id}</td><td>{h.session_id}</td><td>{h.kind}</td>
                <td>{h.target}</td><td>{h.state}</td><td>{h.occ_ledger || "—"}</td><td>{h.policy_snap}</td><td>{h.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {msg && <div className="msg">{msg}</div>}
    </div>
  );
}
