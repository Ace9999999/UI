"use client";

import {useEffect, useState} from "react";
import Button from "../../components/button";
import styles from "./operations.module.css";
import {when} from "./views";

function OperatorField({operators, required = false}) {
  return <label>客户归属<select name="operator" defaultValue={required ? undefined : ""} required={required}>
    <option value="">主账号直管</option>
    {operators.filter(row=>row.enabled).map(row=><option key={row.id} value={row.id}>{row.login}</option>)}
  </select></label>;
}

function useOperators(request, primary) {
  const [record,setRecord] = useState({items:[]});
  useEffect(()=>{
    if (!primary) return;
    let active = true;
    request("/subaccounts").then(items=>{if(active)setRecord({items});})
      .catch(error=>{if(active)setRecord({items:[],error:error.message});});
    return ()=>{active=false;};
  },[request,primary]);
  return record;
}

export function CustomerCreator({request, primary, initiallyOpen = false, changed}) {
  const [open,setOpen] = useState(initiallyOpen);
  const [busy,setBusy] = useState(false);
  const [record,setRecord] = useState(null);
  const [error,setError] = useState("");
  const operators = useOperators(request,primary && open);

  async function create(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setBusy(true);setError("");
    try {
      const operator = fields.get("operator");
      const result = await request("/customers",{login:fields.get("login"),region:fields.get("region"),
        ...(primary && operator ? {operator_id:Number(operator)} : {})});
      setRecord(result);setOpen(false);
      await changed();
    } catch (failure) {setError(failure.message);}
    finally {setBusy(false);}
  }

  return <section className={styles.card}>
    <div className={styles.cardHead}><h2>客户开户</h2>
      <Button onClick={()=>{setOpen(!open);setRecord(null);setError("");}} disabled={busy}>{open?"收起":"添加前端账号"}</Button>
    </div>
    {error && <p role="alert" className={styles.notice}>{error}</p>}
    {open && <form className={styles.controlFields} onSubmit={create}>
      <label>开户邮箱或手机号<input name="login" required maxLength={190} autoComplete="off"/></label>
      <label>客户地区<select name="region"><option value="MX">墨西哥</option><option value="RO">罗马尼亚</option></select></label>
      {primary && <OperatorField operators={operators.items}/>}
      {operators.error && <p role="alert">{operators.error}</p>}
      <Button type="submit" variant="primary" disabled={busy}>确认开户</Button>
    </form>}
    {record && <div className={styles.panel} role="status">
      <p>{record.login} 已开户</p>
      <label>初始登录密码<input value={record.initial_password} readOnly onFocus={event=>event.target.select()}/></label>
      <Button onClick={()=>setRecord(null)}>关闭凭据显示</Button>
    </div>}
  </section>;
}

export default function CustomerSettings({owner, request, primary, changed}) {
  const [settings,setSettings] = useState(null);
  const [events,setEvents] = useState(null);
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState("");
  const [error,setError] = useState("");
  const operators = useOperators(request,primary);
  const path = `/customers/${owner}`;
  useEffect(()=>{
    let active = true;
    request(path+"/account-settings").then(data=>{if(active)setSettings(data);})
      .catch(failure=>{if(active)setError(failure.message);});
    return ()=>{active=false;};
  },[request,path]);

  async function update(event, type) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setBusy(true);setMessage("");setError("");
    try {
      let result;
      if (type==="transfer") {
        const operator = fields.get("operator");
        result = await request(path+"/transfer",{operator_id:operator ? Number(operator) : null});
      } else {
        const values = {vip_level:Number(fields.get("vip"))};
        if (primary) Object.assign(values,{loans_enabled:fields.has("loan"),
          withdrawals_blocked:fields.has("withdrawals"),login_blocked:fields.has("login")});
        result = await request(path+"/account-settings",values,"PATCH");
      }
      setSettings(result);setMessage(type==="transfer" ? "客户归属已更新" : "账号设置已保存");
      setEvents(null);
      await changed();
    } catch(failure) {setError(failure.message);}
    finally {setBusy(false);}
  }

  return <div className={styles.stack}>
    {error && <p className={styles.notice} role="alert">{error}</p>}
    {message && <p className={styles.notice} role="status">{message}</p>}
    {!settings ? !error && <p role="status">读取账号设置</p> : <>
      <form className={styles.controlFields} onSubmit={event=>update(event,"settings")}>
        <label>VIP 等级<select name="vip" defaultValue={settings.vip_level}>
          <option value="0">关闭 VIP</option>
          {Array.from({length:9},(_,index)=><option key={index+1} value={index+1}>VIP {index+1}</option>)}
        </select></label>
        {primary && <>
          <label className={styles.checkField}><input type="checkbox" name="loan" defaultChecked={settings.loans_enabled}/>开通贷款</label>
          <label className={styles.checkField}><input type="checkbox" name="withdrawals" defaultChecked={settings.withdrawals_blocked}/>限制提现</label>
          <label className={styles.checkField}><input type="checkbox" name="login" defaultChecked={settings.login_blocked}/>限制登录</label>
        </>}
        <Button type="submit" variant="primary" disabled={busy}>保存账号设置</Button>
      </form>
      <p>当前归属 · {settings.assigned.length ? settings.assigned.map(row=>row.login).join("、") : "主账号直管"}</p>
      {primary && <form className={styles.controlFields} onSubmit={event=>update(event,"transfer")}>
        <OperatorField operators={operators.items}/>
        {operators.error && <p role="alert">{operators.error}</p>}
        <Button type="submit" disabled={busy || Boolean(operators.error)}>转移客户</Button>
      </form>}
      {primary && <>
        <Button onClick={async()=>{
          try {setEvents((await request(path+"/account-events")).items);}
          catch(failure) {setError(failure.message);}
        }}>查看账号操作记录</Button>
        {events && <ul className={styles.rows}>{events.map((row,index)=><li key={`${row.created}-${index}`}>
          <span>{when(row.created)} · {row.actor}</span><span>{({open:"打开镜像",close:"退出镜像",settings:"修改设置",
            create:"后台开户",register:"客户注册",transfer:"转移客户"})[row.action] || "镜像内提交"}{row.route ? ` · ${row.route}` : ""}</span>
        </li>)}</ul>}
      </>}
    </>}
  </div>;
}
