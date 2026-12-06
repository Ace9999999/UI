"use client";

import {useCallback, useEffect, useState} from "react";
import useSupportUpdates from "../../mobile/src/useSupportUpdates";
import Button from "../../components/button";
import styles from "./operations.module.css";
import {money, when} from "./views";

const kinds = {deposit:"入账申请",withdrawal:"出账申请",identity:"身份审核",margin:"融资申请",
  bank:"银行卡变更",name:"姓名变更",password:"登录密码变更",funds_pin:"资金密码变更",loan:"贷款申请"};
const states = {pending:"已提交待审批",needs_info:"待补件",supplemented:"已补件",approved:"已通过",rejected:"已驳回",cancelled:"已撤销",open:"处理中",closed:"已关闭",repay:"已偿还"};
const bankChanges = {add:"添加银行卡",default:"设为默认",remove:"解绑"};

function useQueue(api, token, path, revision = 0) {
  const [version, setVersion] = useState(0);
  const [result, setResult] = useState(null);
  useEffect(()=>{
    if (!path) return;
    let active = true;
    async function load() {
      try {
        const data = await api(path,token);
        if (active) setResult({path,version,data});
      } catch(error) {
        if (active) setResult({path,version,error:error.message});
      }
    }
    load();
    return ()=>{active=false;};
  },[api,token,path,version,revision]);
  const fresh = result?.path===path ? result : null;
  return {...fresh,reload:()=>setVersion(value=>value+1)};
}

function Status({query}) {
  if (query.error) return <p className={styles.notice} role="alert">{query.error} <Button onClick={query.reload}>重试</Button></p>;
  if (!query.data) return <p className={styles.hint} role="status">加载中</p>;
  if (query.data.items?.length===0) return <p className={styles.empty}>暂无记录</p>;
  return null;
}

export function SupportQueue({api, token, admin, run, busy}) {
  const listen = useCallback((path,{signal})=>api(path,token,undefined,"GET",signal),[api,token]);
  const revision = useSupportUpdates(listen);
  const [status,setStatus] = useState("open");
  const [pages,setPages] = useState([]);
  const [id,setId] = useState(null);
  const [body,setBody] = useState("");
  const [draft,setDraft] = useState(null);
  const [history,setHistory] = useState([]);
  const before = pages.at(-1);
  const beforeMessage = history.at(-1);
  const queue = useQueue(api,token,`/support/tickets?status=${status}${before==null?"":"&before="+before}`,before==null ? revision : 0);
  const ticket = useQueue(api,token,id ? `/support/tickets/${id}${beforeMessage==null?"":"?before="+beforeMessage}` : null,
    beforeMessage==null ? revision : 0);
  function open(identifier) {setId(identifier);setBody("");setDraft(null);setHistory([]);}
  function send(event) {
    event.preventDefault();
    const reply = draft || {id:crypto.randomUUID(),body:body.trim()};
    setDraft(reply);
    run(async()=>{
      await api(`/support/tickets/${id}/messages`,token,reply);
      setBody("");setDraft(null);setHistory([]);ticket.reload();queue.reload();
    });
  }
  return <div className={styles.fill}>
    <section className={styles.card}>
      <div className={styles.cardHead}><h2>客户对话</h2>
        <div className={styles.actions}>
          <select aria-label="工单状态" value={status} onChange={event=>{setStatus(event.target.value);setPages([]);open(null);}}>
            <option value="open">处理中</option><option value="closed">已关闭</option>
          </select>
          <Button type="button" onClick={()=>{queue.reload();ticket.reload();}}>刷新工单</Button>
        </div>
      </div>
      <Status query={queue}/>
      <ul className={styles.rows}>{queue.data?.items.map(item=><li key={item.id}>
        <span>{item.subject} · {item.login} · {states[item.status]}</span>
        <Button onClick={()=>open(item.id)}>查看</Button>
      </li>)}</ul>
      <div className={styles.actions}>
        {pages.length>0 && <Button onClick={()=>setPages(values=>values.slice(0,-1))}>上一页</Button>}
        {queue.data?.next_before!=null && <Button onClick={()=>setPages(values=>[...values,queue.data.next_before])}>下一页</Button>}
      </div>
    </section>
    {id && <section className={styles.card}>
      <Status query={ticket}/>
      {ticket.data && <>
        <h2>{ticket.data.subject}</h2>
        <p className={styles.hint}>{states[ticket.data.status]} · {ticket.data.login}</p>
        <ul className={styles.rows}>{ticket.data.messages?.map(message=><li key={message.id}>
          <span style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{message.body}</span>
          <span>{message.author_role==="customer"?"客户":"运营"} · {when(message.created)}</span>
        </li>)}</ul>
        <div className={styles.actions}>
          {history.length>0 && <Button onClick={()=>setHistory(values=>values.slice(0,-1))}>较新消息</Button>}
          {ticket.data.next_before!=null && <Button onClick={()=>setHistory(values=>[...values,ticket.data.next_before])}>较早消息</Button>}
        </div>
        {admin && ticket.data.status==="open" && <form className={styles.stack} onSubmit={send}>
          <label>回复内容<textarea required maxLength={1800} value={body}
            onChange={event=>{setBody(event.target.value);setDraft(null);}}/></label>
          <div className={styles.actions}>
            <Button type="submit" disabled={busy || !body.trim()}>回复</Button>
            <Button type="button" disabled={busy} onClick={()=>run(async()=>{
              await api(`/support/tickets/${id}/close`,token,{});ticket.reload();queue.reload();
            })}>关闭工单</Button>
          </div>
        </form>}
      </>}
    </section>}
  </div>;
}

export function RequestQueue({api, token, run, busy, initialId = null}) {
  const [kind,setKind] = useState("");
  const [status,setStatus] = useState("pending");
  const [offset,setOffset] = useState(0);
  const [id,setId] = useState(initialId);
  const [reason,setReason] = useState("");
  const query = useQueue(api,token,`/requests?offset=${offset}${kind?"&kind="+kind:""}${status?"&status="+status:""}`);
  const selected = query.data?.items.find(row=>row.id===id);
  function decide(action) {
    run(async()=>{
      await api(`/requests/${selected.kind}/${selected.id}/${action}`,token,{reason:reason.trim()});
      setId(null);setReason("");query.reload();
    });
  }
  return <div className={styles.fill}>
    <section className={styles.card}>
      <h2>业务申请</h2>
      <div className={styles.actions}>
        <select aria-label="类型" value={kind} onChange={e=>{setKind(e.target.value);setOffset(0);setId(null);}}>
          <option value="">全部类型</option>{Object.entries(kinds).map(([value,label])=><option value={value} key={value}>{label}</option>)}
        </select>
        <select aria-label="审核状态" value={status} onChange={e=>{setStatus(e.target.value);setOffset(0);setId(null);}}>
          <option value="">全部状态</option>{["pending","needs_info","approved","rejected","cancelled"].map(state=>
            <option value={state} key={state}>{states[state]}</option>)}
        </select>
        <Button type="button" onClick={query.reload}>刷新申请列表</Button>
      </div>
      <Status query={query}/>
      <ul className={styles.rows}>{query.data?.items.map(row=><li key={row.id}>
        <span>{kinds[row.kind]} · {row.login} · {states[row.status]} {row.amount && money(row.amount,row.currency)}</span>
        <Button onClick={()=>{setId(row.id);setReason("");}}>详情</Button>
      </li>)}</ul>
      <div className={styles.actions}>
        {offset>0 && <Button onClick={()=>setOffset(offset-20)}>上一页</Button>}
        {query.data?.next_offset!=null && <Button onClick={()=>setOffset(query.data.next_offset)}>下一页</Button>}
      </div>
    </section>
    {selected && <section className={styles.card}>
      <h2>{kinds[selected.kind]} · {selected.login}</h2>
      <p>{states[selected.status]} · {when(selected.created)}</p>
      <p className={styles.hint}>{selected.review_lane==="assigned" ? "客户所属子操作员" : "主账号审批"}</p>
      {selected.kind==="name" && <p>申请姓名 {selected.details.name}</p>}
      {selected.kind==="bank" && <p>{bankChanges[selected.details.action]} · {selected.details.label} · •••• {selected.details.last_four}</p>}
      {selected.kind==="password" && <p className={styles.hint}>审批通过后，客户需使用新密码重新登录。</p>}
      {selected.kind==="funds_pin" && <p className={styles.hint}>{selected.details.action==="reset" ? "重置资金密码" : "设置或修改资金密码"}。审批通过后生效。</p>}
      {selected.details.bank_account && <p>测试收款方式 {selected.details.bank_account.label} · •••• {selected.details.bank_account.last_four}</p>}
      {selected.details.region && <p>地区 {selected.details.region} · {selected.details.scenario==="verified"?"标准测试":"需复核测试"}</p>}
      {selected.details.estimate && <p>期限 {selected.details.days} 天 · 测算利息 {money(selected.details.estimate.interest,selected.currency)}</p>}
      <ul className={styles.rows}>{selected.events.map((event,index)=><li key={index}>
        <span>{states[event.action]} · {event.actor} · {when(event.created)}{event.reason ? ` · ${event.reason}` : ""}</span>
        {selected.currency && <span>余额 {money(event.cash_delta,selected.currency)} · 冻结 {money(event.hold_delta,selected.currency)}</span>}
      </li>)}</ul>
      {selected.can_decide && selected.status==="pending" && <div className={styles.stack}>
        <label>审核原因<textarea value={reason} maxLength={240} onChange={e=>setReason(e.target.value)}/></label>
        <div className={styles.actions}>
          <Button type="button" disabled={busy || !reason.trim()} onClick={()=>decide("approve")}>通过</Button>
          {selected.kind==="identity" && <Button type="button" disabled={busy || !reason.trim()} onClick={()=>decide("request-info")}>要求补件</Button>}
          <Button type="button" disabled={busy || !reason.trim()} onClick={()=>decide("reject")}>驳回</Button>
        </div>
      </div>}
    </section>}
  </div>;
}

export function ApprovalPreview({api, token, delegate, revision, open}) {
  const query = useQueue(api,token,"/requests?status=pending",revision);
  return <section className={styles.card} aria-label={delegate?"名下待办":"审批队列"}>
    <header className={styles.cardHead}><h2>{delegate?"待办事项":"审批队列"}</h2>
      <button type="button" className={styles.link} onClick={()=>open()}>查看全部</button></header>
    <Status query={query}/>
    {query.data?.items.length>0 && <ul className={styles.todo}>
      {query.data.items.slice(0,4).map(row=><li key={row.id}>
        <span>{kinds[row.kind] || row.kind}<small>{row.login} · {when(row.created)}</small></span>
        <button type="button" className={styles.link} onClick={()=>open(row.id)}>查看</button>
      </li>)}
    </ul>}
  </section>;
}
