"use client";

import {useEffect, useState} from "react";
import Button from "../../components/button";
import styles from "./operations.module.css";
import finance from "./account-finance.module.css";
import {money, when} from "./views";

const dailyDate = new Intl.DateTimeFormat("zh-CN", {month:"numeric", day:"numeric", timeZone:"UTC"});
const movementLabels = {deposit:"存款",withdrawal:"提现",loan:"贷款发放",stock:"股票",fx:"交易换汇",
  quant:"量化",fund:"基金",block:"大宗交易",ipo:"IPO",capital:"本金调整"};

function movementLabel(row) {
  return row.kind==="loan" && row.event==="repay" ? "贷款还款" : movementLabels[row.kind] ?? row.kind;
}

function LedgerRows({items, currency, primary, openCustomer}) {
  return <table className={finance.ledger} aria-label="资金变动记录">
    <thead><tr><th scope="col">客户</th><th scope="col">操作类型</th><th scope="col">记账时间</th>
      <th scope="col">关联单号</th><th scope="col">经办信息</th><th scope="col">金额变动</th></tr></thead>
    <tbody>{items.map(row=><tr key={row.id}>
      <td><button type="button" className={styles.link} onClick={()=>openCustomer(row.user_id,"movements")}>{row.login}</button></td>
      <td><span className={finance.cellLabel} aria-hidden="true">操作类型</span>{movementLabel(row)}</td>
      <td><span className={finance.cellLabel} aria-hidden="true">记账时间</span>{when(row.created)}</td>
      <td><span className={finance.cellLabel} aria-hidden="true">关联单号</span>{row.request_id ?? "—"}</td>
      <td><span className={finance.cellLabel} aria-hidden="true">经办信息</span>
        {row.approver ?? "—"}
        {primary && row.operators.length>0 && <small>所属：{row.operators.join("、")}</small>}</td>
      <td className={row.cash_delta>0 ? finance.positive : finance.negative}>
        <span className={finance.cellLabel} aria-hidden="true">金额变动</span>
        {row.cash_delta>0 ? "+" : ""}{money(row.cash_delta,currency)}</td>
    </tr>)}</tbody>
  </table>;
}

function DailyTrend({days, currency}) {
  const max = Math.max(1, ...days.flatMap(day=>[day.inbound,day.outbound]));
  const summary = days.reduce((total,item)=>[total[0]+item.inbound,total[1]+item.outbound],[0,0]);
  const stride = days.length > 7 ? 5 : 1;
  return <>
    <div className={styles.cashTotals}>
      <div><span className={styles.incomeDot}/>入账 <strong>{money(summary[0], currency)}</strong></div>
      <div><span className={styles.outgoingDot}/>出账 <strong>{money(summary[1], currency)}</strong></div>
    </div>
    <ol className={styles.cashChart} aria-label="按日统计的入账和出账">
      {days.map((day,index)=>{
        const label = dailyDate.format(new Date(day.day));
        return <li key={day.day} aria-label={`${label} 入账 ${money(day.inbound,currency)}，出账 ${money(day.outbound,currency)}`}
          title={`${label} · 入账 ${money(day.inbound,currency)} · 出账 ${money(day.outbound,currency)}`}>
          <div className={styles.cashBars} aria-hidden="true">
            <i style={{height:`${100*day.inbound/max}%`}}/>
            <i style={{height:`${100*day.outbound/max}%`}}/>
          </div>
          {index % stride === 0 && <small aria-hidden="true">{label}</small>}
        </li>;
      })}
    </ol>
  </>;
}

export default function CashOverview({request, primary, openCustomer, ledger = false}) {
  const [currency,setCurrency] = useState("USD");
  const [days,setDays] = useState("7");
  const [category,setCategory] = useState("all");
  const [operator,setOperator] = useState("");
  const [offset,setOffset] = useState(0);
  const [revision,setRevision] = useState(0);
  const [record,setRecord] = useState(null);
  const timezone = new Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const query = `/dashboard/cash?currency=${currency}&days=${days}&category=${category}&offset=${offset}&tz=${encodeURIComponent(timezone)}${operator ? `&operator_id=${operator}` : ""}`;
  useEffect(()=>{
    let active = true;
    request(query).then(data=>{if(active)setRecord({query,data});})
      .catch(error=>{if(active)setRecord({query,error:error.message});});
    return ()=>{active=false;};
  },[request,query,revision]);
  const data = record?.query===query ? record.data : null;
  const totals = data?.trend.reduce((sum,day)=>({
    inbound:sum.inbound+day.inbound,
    outbound:sum.outbound+day.outbound,
  }),{inbound:0,outbound:0});
  return <section className={ledger ? finance.screen : styles.card} aria-labelledby="cash-overview">
    {ledger && totals && <dl className={finance.metrics} aria-label="所选期间资金汇总">
      <div><dt>期间入账</dt><dd className={finance.positive}>{money(totals.inbound,currency)}</dd></div>
      <div><dt>期间出账</dt><dd>{money(totals.outbound,currency)}</dd></div>
      <div><dt>净变动</dt><dd>{money(totals.inbound-totals.outbound,currency)}</dd></div>
      <div><dt>本页流水</dt><dd>{data.items.length}</dd></div>
    </dl>}
    <div className={ledger ? finance.panel : undefined}>
    <div className={styles.cardHead}>
      <h2 id="cash-overview">{ledger ? "资金变动记录" : "进出账趋势"}</h2>
      <div className={ledger ? finance.filters : styles.cashFilters}>
        <select aria-label="进出账币种" value={currency} onChange={event=>{setCurrency(event.target.value);setOffset(0);}}>
          <option>USD</option><option>MXN</option><option>RON</option>
        </select>
        <select aria-label="进出账期间" value={days} onChange={event=>{setDays(event.target.value);setOffset(0);}}>
          <option value="7">最近 7 天</option><option value="30">最近 30 天</option>
        </select>
        <select aria-label="进出账类型" value={category} onChange={event=>{setCategory(event.target.value);setOffset(0);}}>
          <option value="all">全部记账</option><option value="funding">存款和提现</option>
          <option value="loan">贷款与还款</option><option value="trading">交易与产品</option><option value="capital">本金调整</option>
        </select>
        {primary && <select aria-label="子操作员" value={operator} onChange={event=>{setOperator(event.target.value);setOffset(0);}}>
          <option value="">全部客户</option>
          {(record?.data?.operators ?? []).map(row=><option key={row.id} value={row.id}>{row.login}</option>)}
        </select>}
        <Button onClick={()=>setRevision(value=>value+1)}>刷新</Button>
      </div>
    </div>
    {record?.query===query && record.error && <p className={styles.notice} role="alert">进出账数据加载失败。</p>}
    {!data && !(record?.query===query && record.error) && <p role="status" className={styles.hint}>正在加载进出账数据</p>}
    {data && <>
      {!ledger && <><DailyTrend days={data.trend} currency={currency}/><h3>客户进出账明细</h3></>}
      {!data.items.length && <p className={styles.empty}>期间内没有已入账记录。</p>}
      {ledger && data.items.length>0 && <LedgerRows items={data.items} currency={currency} primary={primary} openCustomer={openCustomer}/>}
      {!ledger && <ul className={styles.cashRows}>{data.items.map(row=><li key={row.id}>
        <div><button className={styles.link} onClick={()=>openCustomer(row.user_id,"movements")}>{row.login}</button>
          <small>{movementLabel(row)} · {when(row.created)}</small></div>
        <div>{primary && row.operators.length>0 && <small>{row.operators.join("、")}</small>}
          {row.approver && <small>经办账号 {row.approver}</small>}</div>
        <span className={row.cash_delta>0 ? styles.up : styles.down}>{money(row.cash_delta,currency)}</span>
      </li>)}</ul>}
      {(offset>0 || data.next_offset!=null) && <div className={styles.actions}>
        <Button disabled={offset===0} onClick={()=>setOffset(offset-20)}>上一页</Button>
        <Button disabled={data.next_offset==null} onClick={()=>setOffset(data.next_offset)}>下一页</Button>
      </div>}
    </>}
    </div>
  </section>;
}
