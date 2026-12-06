import styles from "./operations.module.css";
import {useState} from "react";

export const currencies = {US:"USD", MX:"MXN", RO:"RON"};
export const marketNames = {US:"美国", MX:"墨西哥", RO:"罗马尼亚"};
export const healthLabels = {demo:"参考报价", available:"盘中可用", stale:"报价过期", closed:"已闭市", eod:"仅收盘数据", unavailable:"不可用"};
export const orderLabels = {pending:"挂单", partial:"部分成交", filled:"已成交", cancelled:"已撤单", expired:"已到期", rejected:"已拒绝"};
const healthy = ["demo","available","closed","eod"];
const orderTones = {pending:"wait", partial:"wait", filled:"ok", rejected:"bad"};
const columns = ["USD","MXN","RON"];

export const date = timestamp => timestamp == null ? "—" : new Date(timestamp * 1000).toLocaleString("zh-CN", {hour12:false});
export const money = (cents,currency) => cents == null ? "—" : new Intl.NumberFormat("zh-CN",{
  style:"currency",currency,currencyDisplay:"code",
}).format(cents / 100);
const whole = cents => cents == null ? "—" : Math.floor(cents / 100).toLocaleString("en-US");
const midnight = (back=0) => { const day = new Date(); day.setHours(0,0,0,0); day.setDate(day.getDate()-back); return day.getTime()/1000; };

export function when(timestamp) {
  if (timestamp == null) return "—";
  const value = new Date(timestamp * 1000);
  const time = value.toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit",hour12:false});
  if (timestamp >= midnight()) return `今天 ${time}`;
  if (timestamp >= midnight(1)) return `昨天 ${time}`;
  return `${value.getMonth()+1}月${value.getDate()}日`;
}

// Share of the starting funds that is no longer free: spent on holdings or held for open orders.
const used = wallet => wallet.initial > 0 ? Math.min(100, Math.max(0, Math.round((1 - wallet.available / wallet.initial) * 100))) : 0;

export function Tag({tone="mute", children}) { return <i className={`${styles.tag} ${styles[tone]}`}>{children}</i>; }
export const OrderTag = ({status}) => <Tag tone={orderTones[status]}>{orderLabels[status] || status}</Tag>;
const Bar = ({value}) => <span className={styles.bar}><b style={{width:`${value}%`}}/></span>;

function Card({title, extra, className="", children}) {
  return <section className={`${styles.card} ${className}`}><header className={styles.cardHead}><h2>{title}</h2>{extra}</header>{children}</section>;
}

function CashSelector({currency, select}) {
  return <div className={styles.switch} role="group" aria-label="统计币种">{columns.map(value=>
    <button key={value} type="button" aria-pressed={currency===value} onClick={()=>select(value)}>{value}</button>
  )}</div>;
}

function cashTotals(customers, currency) {
  return customers.reduce((sum,customer)=>{
    const wallet = customer.wallets.find(row=>row.currency===currency);
    if (wallet) {
      sum.cash += wallet.cash;
      sum.available += wallet.available;
    }
    return sum;
  },{cash:0,available:0});
}

function RoleKpis({items}) {
  return <dl className={styles.roleKpis}>{items.map(([label,value,detail])=>
    <div key={label}><dt>{label}</dt><dd>{value}</dd><small>{detail}</small></div>
  )}</dl>;
}

function CashMetric({cents,currency}) {
  const exact = money(cents,currency);
  const display = new Intl.NumberFormat("zh-CN",{
    notation:"compact",maximumFractionDigits:1,
  }).format(cents/100);
  return <span aria-label={exact} title={exact}>{display}</span>;
}

export function PrimaryHome({overview, currency, selectCurrency, goto, approvals, children}) {
  const {customers, orders} = overview.board;
  const {cash,available} = cashTotals(customers,currency);
  const warnings = overview.markets.filter(row=>!healthy.includes(row.status));
  const customersById = new Map(customers.map(customer=>[customer.id,customer]));
  const [filter,setFilter] = useState("all");
  const operators = overview.operators.filter(row=>filter==="all" || !row.enabled);
  return <div className={styles.roleOverview} data-ops-home="primary">
    <div className={styles.roleOverviewMain}>
      <RoleKpis items={[
        ["运营子账户",overview.operators.length,`${overview.operators.filter(row=>row.enabled).length} 个启用`],
        ["平台账户资金",<CashMetric cents={cash} currency={currency}/>,`${currency} · 全部客户资金`],
        ["资金冻结",<CashMetric cents={cash-available} currency={currency}/>,`${currency} · ${orders.pending} 笔未完成订单`],
        ["行情告警",warnings.length,"全平台市场"],
      ]}/>
      <Card title="子账户总览" extra={<div className={styles.switch} role="group" aria-label="筛选子账户">
        {[["all","全部"],["disabled","已停用"]].map(([key,label])=>
          <button type="button" key={key} aria-pressed={filter===key} onClick={()=>setFilter(key)}>{label}</button>)}
      </div>}>
        {operators.length ? <div className={styles.scroll}><table className={styles.table}>
          <thead><tr><th>子账户</th><th className={styles.num}>客户</th><th className={styles.num}>资金余额</th>
            <th className={styles.num}>冻结资金</th><th>状态</th></tr></thead>
          <tbody>{operators.slice(0,8).map(row=>{
            const team = row.customer_ids.map(id=>customersById.get(id)).filter(Boolean);
            const totals = cashTotals(team,currency);
            return <tr key={row.id}><td>{row.login}</td><td className={styles.num}>{row.customer_ids.length}</td>
              <td className={styles.num}>{money(totals.cash,currency)}</td>
              <td className={styles.num}>{money(totals.cash-totals.available,currency)}</td>
              <td><Tag tone={row.enabled?"ok":"mute"}>{row.enabled?"已启用":"已停用"}</Tag></td></tr>;
          })}</tbody>
        </table></div> : <p className={styles.empty}>暂无符合条件的运营子账户</p>}
        <footer className={styles.roleTableFoot}><CashSelector currency={currency} select={selectCurrency}/>
          <button className={styles.link} type="button" onClick={()=>goto("subaccounts")}>查看全部</button></footer>
      </Card>
    </div>
    <aside className={styles.roleOverviewSide}>
      {approvals}
      <Card title="全平台风险状态">
        <ul className={styles.todo}>{overview.markets.map(row=><li key={row.market}>
          <span>{marketNames[row.market]}</span>
          <Tag tone={healthy.includes(row.status)?"ok":"bad"}>{healthLabels[row.status] || row.status}</Tag>
        </li>)}</ul>
        <button className={styles.link} type="button" onClick={()=>goto("markets")}>查看行情状态</button>
      </Card>
    </aside>
    {children && <div className={styles.roleAdditional}>{children}</div>}
  </div>;
}

export function DelegateHome({overview, currency, selectCurrency, goto, openCustomer, approvals, children}) {
  const {customers, orders, permissions} = overview.board;
  const canSeeOrders = permissions.includes("orders");
  const canSeeFunds = permissions.includes("funding");
  const {cash,available} = cashTotals(customers,currency);
  const activeInvites = overview.invites.filter(row=>row.status==="active").length;
  const [filter,setFilter] = useState("all");
  const assigned = customer=>!customer.disabled && !customer.login_blocked;
  const clients = customers.filter(row=>filter==="all" || !assigned(row));
  return <div className={styles.roleOverview} data-ops-home="delegate">
    <div className={styles.roleOverviewMain}>
      <RoleKpis items={[
        ["名下客户",customers.length,"当前分配范围"],
        ["客户资金余额",canSeeFunds?<CashMetric cents={cash} currency={currency}/>:"—",currency],
        ["今日订单",canSeeOrders?orders.today:"—","名下客户"],
        ["可用邀请码",activeInvites,"本子账户"],
      ]}/>
      <Card title="名下客户" extra={<div className={styles.switch} role="group" aria-label="筛选名下客户">
        {[["all","全部"],["restricted","受限"]].map(([key,label])=>
          <button type="button" key={key} aria-pressed={filter===key} onClick={()=>setFilter(key)}>{label}</button>)}
      </div>}>
        {clients.length ? <div className={styles.scroll}><table className={styles.table}>
          <thead><tr><th>客户</th>{canSeeFunds && <><th className={styles.num}>资金余额</th><th className={styles.num}>可用资金</th></>}
            {canSeeOrders && <th className={styles.num}>订单</th>}<th>状态</th></tr></thead>
          <tbody>{clients.slice(0,8).map(row=>{
            const wallet = row.wallets.find(item=>item.currency===currency);
            return <tr key={row.id}><td><button type="button" className={styles.plain} onClick={()=>openCustomer(row.id)}>{row.login}</button></td>
              {canSeeFunds && <><td className={styles.num}>{money(wallet?.cash,currency)}</td>
                <td className={styles.num}>{money(wallet?.available,currency)}</td></>}
              {canSeeOrders && <td className={styles.num}>{row.orders}</td>}
              <td><Tag tone={assigned(row)?"ok":"bad"}>{assigned(row)?"正常":"受限"}</Tag></td></tr>;
          })}</tbody>
        </table></div> : <p className={styles.empty}>暂无符合条件的名下客户</p>}
        <footer className={styles.roleTableFoot}>
          {canSeeFunds && <CashSelector currency={currency} select={selectCurrency}/>}
          <button className={styles.link} type="button" onClick={()=>goto("customers")}>查看全部</button></footer>
      </Card>
    </div>
    <aside className={styles.roleOverviewSide}>
      {canSeeFunds && <Card title="名下资金使用">
        <dl className={styles.roleFacts}><div><dt>可用资金</dt><dd>{money(available,currency)}</dd></div>
          <div><dt>冻结资金</dt><dd>{money(cash-available,currency)}</dd></div></dl>
        {cash>0 && <progress aria-label="资金额度使用" max={cash} value={Math.min(cash,Math.max(0,cash-available))}/>}
        <button className={styles.link} type="button" onClick={()=>goto("cash")}>查看进出账</button>
      </Card>}
      {approvals}
    </aside>
    {children && <div className={styles.roleAdditional}>{children}</div>}
  </div>;
}

export function Home({overview, usageCurrency, setUsageCurrency, goto, openCustomer, children}) {
  const {customers, orders} = overview.board;
  const active = overview.invites.filter(row=>row.status==="active");
  const drafts = overview.content.filter(row=>row.status!=="published").length;
  const faults = overview.markets.filter(row=>!healthy.includes(row.status));
  const disabled = customers.filter(row=>row.disabled != null).length;
  const frozen = columns.map(currency=>[currency, customers.reduce((sum,row)=>
    sum + row.wallets.filter(w=>w.currency===currency).reduce((part,w)=>part + Math.max(0,w.cash-w.available),0),0)])
    .filter(([,cents])=>cents>0);
  const usage = customers.map(row=>({row, wallet:row.wallets.find(w=>w.currency===usageCurrency)}))
    .filter(item=>item.wallet).map(item=>({...item, value:used(item.wallet)})).sort((a,b)=>b.value-a.value).slice(0,8);
  const scoped = Array.isArray(overview.board.permissions);
  const showsOrders = !scoped || overview.board.permissions.includes("orders");
  const kpis = [
    [overview.board.primary_admin?"subaccounts":"customers",overview.board.primary_admin?"运营子账户":"名下客户",
      overview.board.primary_admin?overview.operators.length:customers.length,
      overview.board.primary_admin?`${overview.operators.filter(row=>row.enabled).length} 个启用`:disabled ? `${disabled} 个已停用` : "全部正常"],
    ["customers","今日订单",orders.today, `累计 ${orders.total} 笔`],
    ["customers","挂单中",orders.pending, frozen.length ? `冻结 ${frozen.map(([c,v])=>`${c} ${whole(v)}`).join(" · ")}` : "没有冻结资金"],
    ["invites","可用邀请码",active.length, active.length ? "客户注册后归入对应子账号" : "创建子账号后自动生成"],
  ].filter((_,index)=>(showsOrders || ![1,2].includes(index)) && (overview.canManageCustomers || index!==3));
  const todo = [
    ["customers","挂单中的订单",`${orders.pending} 笔`,"查看"],
    ["content","未发布的草稿",`${drafts} 篇`,drafts ? "去发布" : "查看"],
    ["invites","子账号邀请码",`${active.length} 个可用`,"查看"],
    ["markets","行情状态",faults.length ? `${faults.map(row=>marketNames[row.market]).join("、")}异常` : "三个市场正常","详情"],
  ].filter((_,index)=>(showsOrders || index!==0) && (!scoped || index!==1) && (overview.canManageCustomers || index!==2));
  return <>
    <div className={styles.kpis}>{kpis.map(([target,label,value,note])=>
      <button type="button" key={label} className={styles.kpi} onClick={()=>goto(target)}><span>{label}</span><strong>{value}</strong><small>{note}</small></button>)}</div>
    <div className={styles.home}>
      <div className={styles.stack}>
      {overview.board.primary_admin ? <Card title="子账户总览" extra={<button className={styles.link} type="button" onClick={()=>goto("subaccounts")}>查看全部</button>}>
        {overview.operators.length ? <div className={styles.scroll}><table className={styles.table}>
          <thead><tr><th>运营子账户</th><th className={styles.num}>名下客户</th><th>交易权限</th><th>状态</th></tr></thead>
          <tbody>{overview.operators.slice(0,8).map(row=><tr key={row.id}>
            <td>{row.login}</td><td className={styles.num}>{row.customer_ids.length}</td>
            <td>{row.permissions.includes("trade")?"可代客下单":"按已授予权限访问"}</td>
            <td><Tag tone={row.enabled?"ok":"mute"}>{row.enabled?"已启用":"已停用"}</Tag></td>
          </tr>)}</tbody>
        </table></div> : <p className={styles.empty}>暂无运营子账户</p>}
      </Card> : scoped && <CustomerTable customers={customers} query="" busy={false} open={openCustomer}/>}
      {showsOrders && <Card title="最近订单">
        {orders.recent.length ? <div className={styles.scroll}><table className={styles.table}>
          <thead><tr><th>时间</th><th>客户</th><th>方向</th><th>股票</th><th className={styles.num}>股数</th><th className={styles.num}>金额</th><th>状态</th></tr></thead>
          <tbody>{orders.recent.map(row=><tr key={row.id}><td>{when(row.created)}</td>
            <td><button type="button" className={styles.link} onClick={()=>openCustomer(row.user_id)}>{row.login}</button></td>
            <td className={row.side==="buy"?styles.up:styles.down}>{row.side==="buy"?"买入":"卖出"}</td><td>{row.symbol}</td>
            <td className={styles.num}>{row.quantity}</td><td className={styles.num}>{money(row.amount || null,currencies[row.market])}</td>
            <td><OrderTag status={row.status}/></td></tr>)}</tbody></table></div>
          : <p className={styles.empty}>还没有订单</p>}
      </Card>}
      <Card title="资金占用" extra={<div className={styles.switch}>{columns.map(currency=>
        <button type="button" key={currency} aria-pressed={usageCurrency===currency} onClick={()=>setUsageCurrency(currency)}>{currency}</button>)}</div>}>
        {usage.length ? <ul className={styles.usage}>{usage.map(({row,value})=><li key={row.id}>
          <button type="button" className={styles.plain} onClick={()=>openCustomer(row.id)}>{row.login}</button><Bar value={value}/><small>{value}%</small></li>)}</ul>
          : <p className={styles.empty}>还没有客户</p>}
      </Card>
      </div>
      <div className={styles.stack}>
      <Card title="待处理">
        <ul className={styles.todo}>{todo.map(([target,label,value,action])=><li key={label}><span>{label}<small>{value}</small></span>
          <button type="button" className={styles.link} onClick={()=>goto(target)}>{action}</button></li>)}</ul>
      </Card>
      <Card title="行情">
        <ul className={styles.todo}>{[...overview.markets].sort((a,b)=>Object.keys(currencies).indexOf(a.market)-Object.keys(currencies).indexOf(b.market)).map(row=><li key={row.market}>
          <span>{marketNames[row.market]} · {currencies[row.market]}<small>{healthLabels[row.status]} · {when(row.quote_at)}</small></span>
          <Tag tone={healthy.includes(row.status)?"ok":"bad"}>{healthy.includes(row.status)?"正常":"异常"}</Tag></li>)}</ul>
      </Card>
      </div>
    </div>
    {children}
  </>;
}

export function CustomerTable({customers, query, selected, busy, open, openMirror}) {
  const needle = query.trim().toLowerCase();
  const rows = needle ? customers.filter(row=>row.login.toLowerCase().includes(needle)) : customers;
  return <Card title={`客户 · ${rows.length}`}>
    {rows.length ? <div className={styles.scroll}><table className={`${styles.table} ${styles.people}`}>
      <thead><tr><th>客户</th>{columns.map(currency=><th key={currency} className={styles.num}>{currency} 可用</th>)}
        <th>资金占用</th><th className={styles.num}>持仓</th><th className={styles.num}>订单</th><th>状态</th></tr></thead>
      <tbody>{rows.map(row=>{
        const value = Math.max(0,...row.wallets.map(used));
        return <tr key={row.id} className={selected===row.id ? styles.selected : undefined} onClick={()=>open(row.id)}>
          <td><div className={styles.customerName}>
            <button type="button" className={styles.plain} disabled={busy} aria-pressed={selected===row.id}
              onClick={event=>{event.stopPropagation();open(row.id);}}>{row.login}</button>
            {openMirror && <button type="button" className={styles.mirrorEntry}
              aria-label={`打开 ${row.login} 的 App 镜像`} disabled={busy || row.login_blocked || row.disabled!=null}
              onClick={event=>{event.stopPropagation();openMirror(row);}}>App 镜像</button>}
          </div>
            <small>{marketNames[row.region] || "地区未记录"}{row.orders == null ? "" : row.last_order ? ` · 下单 ${when(row.last_order)}` : " · 还没下过单"}</small></td>
          {columns.map(currency=><td key={currency} className={styles.num}>{whole(row.wallets.find(w=>w.currency===currency)?.available)}</td>)}
          <td title={`${value}%`}><Bar value={value}/></td><td className={styles.num}>{row.positions}</td><td className={styles.num}>{row.orders ?? "—"}</td>
          <td><Tag tone={row.disabled != null || row.login_blocked ? "bad" : "ok"}>
            {row.disabled != null ? "已停用" : row.login_blocked ? "限制登录" : row.vip_level>0 ? `VIP ${row.vip_level}` : "正常"}</Tag></td></tr>;
      })}</tbody></table></div>
      : <p className={styles.empty}>{customers.length ? "没有匹配的邮箱" : "还没有客户。先去生成邀请码。"}</p>}
  </Card>;
}
