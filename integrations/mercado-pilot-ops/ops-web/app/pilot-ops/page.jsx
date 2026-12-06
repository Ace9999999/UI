"use client";

import { useCallback, useRef, useState } from "react";
import Button from "../../components/button";
import styles from "./operations.module.css";
import Content from "./content";
import ProductControls, { productControlErrors } from "./product-controls";
import Subaccounts from "./subaccounts";
import DelegatedTrade, {CancelDelegatedTrade, delegatedTradeErrors} from "./delegated-trade";
import TotpSettings, {totpErrors} from "./totp";
import ProductRecords from "./products";
import {ApprovalPreview, RequestQueue, SupportQueue} from "./queues";
import CashOverview from "./cash-overview";
import CustomerMirror from "./customer-mirror";
import OperationsSignIn from "./sign-in";
import CustomerSettings, {CustomerCreator} from "./customer-settings";
import { CustomerTable, DelegateHome, Home, PrimaryHome, OrderTag, Tag, currencies, date, marketNames, healthLabels, money, when } from "./views";

const feedLabels = {demo_replay:"平台参考报价", twelve_data_delayed:"Twelve Data · 盘中", twelve_data_eod:"Twelve Data · 日线",
  yahoo_delayed:"Yahoo Finance", alpaca_delayed_sip:"Alpaca", disabled:"已停用", unknown:"暂无数据"};
const faultLabels = {permission:"供应商权限不足", rate_limited:"请求额度已用完", no_prices:"无有效报价",
  provider_error:"供应商连接或响应异常", invalid_price:"报价校验失败", origin_stale:"行情源站心跳超时",
  no_origin_report:"行情源站尚未上报", not_configured:"未配置数据源", disabled:"此市场行情已停用"};
const activityLabels = {freeze:"冻结",cancel:"撤单解冻",fill:"成交",buy:"买入",sell:"卖出",expire:"到期",
  capital_allocate:"调整本金",capital_reset:"重置本金",add:"量化划入",remove:"量化收回",confirm:"确认",redeem:"基金赎回",mature:"基金到期兑付",allocate:"配售",release:"解冻",reset:"重置",admin_reset:"后台重置",price_improvement:"价格改善后释放",repay:"偿还贷款"};
const errors = {admin_required:"此操作只允许管理员", primary_admin_required:"此操作只允许主账号",
  operator_required:"此账号没有运营后台权限",
  bad_login:"登录信息有误", session_expired:"登录已过期，请重新登录", invalid_identity:"找不到此账号或账号格式无效",
  invalid_invite:"找不到邀请码", invite_redeemed:"邀请码已兑换", insufficient_cash:"新本金不足以覆盖已有冻结",
  capital_conflict:"同一操作编号的内容已变化", rate_limited:"操作过于频繁", article_not_found:"找不到这篇内容",
  suboperator_not_found:"找不到该运营子账户", invalid_suboperator_customers:"请核对所选客户",
  invalid_suboperator_permissions:"请核对子账户权限", suboperator_permission_required:"当前子账户没有此项权限，请刷新查看",
  customer_management_forbidden:"没有管理此客户的权限", customer_login_restricted:"客户登录已受限",
  login_exists:"该前端账号已存在", withdrawal_restricted:"此客户当前受提现限制", loans_disabled:"此客户当前未开通贷款",
  credential_changed:"客户验证信息已变更，请驳回后让客户重新提交",
  suboperator_identity_in_use:"该登录名已被使用", ...productControlErrors, ...delegatedTradeErrors, ...totpErrors};
async function api(path, token, body, method, signal) {
  const options = {
    cache:"no-store", method:method || (body === undefined ? "GET" : "POST"), signal,
    headers:{...(token ? {Authorization:`Bearer ${token}`} : {}),
      ...(body === undefined ? {} : {"Content-Type":"application/json"})},
    body:body === undefined ? undefined : JSON.stringify(body),
  };
  const load = ()=>fetch("/api/ops"+path,options);
  let response;
  if (options.method === "GET" && !signal) {
    response = await load().catch(()=>null);
    if (!response || response.status>=500) response = await load();
  } else response = await load();
  const data = await response.json().catch(()=>null);
  if (!response.ok || data == null) throw new Error(
    ["session_expired","totp_required","invalid_totp"].includes(data?.detail)
      ? data.detail : errors[data?.detail] || "请求未完成，请核对连接与输入");
  return data;
}

function Empty({items, text="暂无记录"}) { return items?.length ? null : <p className={styles.empty}>{text}</p>; }

const sections = [
  ["home","总览","M3 13h8V3H3zm0 8h8v-6H3zm10 0h8V11h-8zm0-18v6h8V3z"],
  ["customers","客户","M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm-8 8c0-4 4-6 8-6s8 2 8 6z"],
  ["invites","邀请码","M3 6h18v4a2 2 0 0 0 0 4v4H3v-4a2 2 0 0 0 0-4z"],
  ["content","新闻与指南","M4 4h16v16H4zm3 4h10M7 12h10M7 16h6"],
  ["product-controls","产品管理","M4 7h16v13H4zM8 7V4h8v3M4 12h16m-10 0v3h4v-3"],
  ["subaccounts","运营子账户","M3 5h18v14H3zm3 4h6m-6 4h6m4-4h3m-3 4h3"],
  ["totp","动态验证码","M6 9V6a6 6 0 0 1 12 0v3M4 9h16v13H4z"],
  ["support","客服工单","M4 5h16v12H9l-5 3V5z"],
  ["requests","业务审核","M6 4h12v16H6zm3 5h6m-6 4h6m-6 4h4"],
  ["cash","总账","M4 6h16v12H4zm0 4h16m-12 4h4"],
  ["markets","行情状态","M3 17l5-6 4 3 5-8 4 5"],
  ["audit","操作记录","M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zm0 4v5l4 2"],
];
const tabs = [["assets","资产"],["orders","订单"],["movements","流水"],["products","产品"],["settings","账号设置"]];

export default function PilotOperations() {
  const [session,setSession] = useState(null);
  const [section,setSection] = useState("home");
  const [entry,setEntry] = useState(null);
  const [menuOpen,setMenuOpen] = useState(false);
  const [tab,setTab] = useState("assets");
  const [overview,setOverview] = useState(null);
  const [profile,setProfile] = useState(null);
  const [receipt,setReceipt] = useState(null);
  const [movementCursors,setMovementCursors] = useState([null]);
  const [mirror,setMirror] = useState(null);
  const [market,setMarket] = useState("US");
  const [amount,setAmount] = useState("");
  const [reason,setReason] = useState("");
  const [panel,setPanel] = useState(null);
  const [query,setQuery] = useState("");
  const [usageCurrency,setUsageCurrency] = useState("USD");
  const [closeReason,setCloseReason] = useState("");
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState("");
  const [productOwner,setProductOwner] = useState(null);
  const [totpStep,setTotpStep] = useState(false);
  const capitalDraft = useRef(null);
  const admin = session?.role === "admin";
  const primary = overview?.board.primary_admin === true;
  const scoped = session?.role === "suboperator";
  const permissions = overview?.board.permissions ?? [];
  const canSeeOrders = !scoped || permissions.includes("orders");
  const canSeeFunding = !scoped || permissions.includes("funding");
  const canTrade = admin || (scoped && permissions.includes("trade"));
  const manageCustomers = primary || scoped;
  const canMirror = primary || (scoped && canSeeOrders && canSeeFunding);
  const token = session?.token;
  const productRequest = useCallback((path,body,method)=>api(path,token,body,method),[token]);

  const clearSession = useCallback(()=>{
    setSession(null);setOverview(null);setProfile(null);setReceipt(null);setMirror(null);setSection("home");setEntry(null);setQuery("");setProductOwner(null);setTotpStep(false);
  },[]);

  async function run(action) {
    if (busy) return;
    setMessage("");setBusy(true);
    try { await action(); }
    catch(error) {
      if (error.message === "session_expired") clearSession();
      setMessage(errors[error.message] || error.message);
    } finally { setBusy(false); }
  }

  async function loadOverview(auth, role=session?.role) {
    const since = Math.floor(new Date().setHours(0,0,0,0) / 1000);
    const subordinate = role === "suboperator";
    const [customers,markets,board] = await Promise.all(
      ["/customers","/markets",`/dashboard?since=${since}`].map(path=>api(path,auth)));
    const canManageCustomers = board.primary_admin || subordinate;
    const [invites,audit,content,operators] = await Promise.all([
      canManageCustomers ? api("/referral-invites",auth) : [],
      subordinate ? {items:[]} : api("/audit",auth),
      subordinate ? [] : api("/content",auth),
      board.primary_admin ? api("/subaccounts",auth) : [],
    ]);
    setOverview({customers,invites,markets,audit,content,board,canManageCustomers,operators});
  }

  function signIn(event) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    run(async ()=>{
      let auth;
      try {
        auth = await api("/login",null,Object.fromEntries(values));
      } catch (failure) {
        if (["totp_required","invalid_totp"].includes(failure.message)) setTotpStep(true);
        throw failure;
      }
      await loadOverview(auth.token,auth.role);
      setTotpStep(false);
      setSession(auth);
    });
  }

  async function loadCustomer(id) {
    const path = `/customers/${id}`;
    const [account,orders,movements,products] = await Promise.all(
      [api(path,token),canSeeOrders ? api(path+"/orders",token) : null,
       canSeeFunding ? api(path+"/funding",token) : null,api(path+"/products",token)]);
    setProfile({account,orders,movements,products});
    setMovementCursors([null]);setReceipt(null);
  }

  async function refreshCancelledOrder(order) {
    setReceipt(previous=>previous?.order.id===order.id ? {...previous,order} : previous);
    await run(async()=>{
      const path = `/customers/${profile.account.id}`;
      await loadCustomer(profile.account.id);
      setReceipt(await api(path+`/orders/${order.id}`,token));
      await loadOverview(token);
    });
  }

  function openCustomer(id, customerTab = "assets") {
    setSection("customers");
    run(async ()=>{
      setPanel(null);setReason("");setAmount("");capitalDraft.current=null;
      setCloseReason("");setTab(customerTab);
      setProfile(null);setReceipt(null);
      await loadCustomer(id);
    });
  }

  function openMirror(row) {
    run(async()=>{
      const grant = await api(`/customers/${row.id}/mirror`,token,{});
      setMirror({...grant,owner:row.id,login:row.login,vipLevel:row.vip_level,
        canTrade:primary || permissions.includes("trade")});
    });
  }

  function closeMirror() {
    const previous = mirror;
    setMirror(null);
    if (!previous) return;
    api(`/customers/${previous.owner}/mirror/${previous.id}`,token,undefined,"DELETE")
      .catch(failure=>{if(failure.message!=="session_expired")setMessage(failure.message);});
  }

  // The customer page opens on a person so the detail column is never blank.
  function goto(id, initial = null) {
    if ((id==="product-controls" && !admin) || (id==="subaccounts" && !primary) || (id==="invites" && !manageCustomers)) return;
    if (id === "product-controls" && section !== id) setProductOwner(null);
    setMessage("");setSection(id);setEntry(initial);setMenuOpen(false);
    const first = overview.board.customers[0];
    if (id === "customers" && !profile && first) openCustomer(first.id);
  }

  function manageCustomerWallet() {
    setMessage("");
    setProductOwner(profile.account.id);
    setSection("product-controls");
  }

  function applyCapital(action) {
    const id = profile.account.id;
    const requested = amount.trim();
    if (action === "allocate" && (!/^\d+(?:\.\d{1,2})?$/.test(requested) || Number(requested)>1_000_000)) {
      setMessage("请输入 0 到 1,000,000 之间的金额，最多两位小数");return;
    }
    if (!reason.trim()) {setMessage("请填写本次资金操作的原因");return;}
    const change = {action,market,reason:reason.trim(),amount:action==="reset" ? null : Math.round(Number(requested)*100)};
    const signature = JSON.stringify([id,change]);
    if (capitalDraft.current?.signature !== signature) capitalDraft.current = {signature,id:crypto.randomUUID()};
    const body = {...change,id:capitalDraft.current.id};
    run(async ()=>{
      await api(`/customers/${id}/capital`,token,body);
      setPanel(null);setAmount("");setReason("");
      setMessage(`资金操作已记账 · ${body.id}`);
      await Promise.all([loadCustomer(id),loadOverview(token)]);
      capitalDraft.current=null;
    });
  }

  function disableAccount() {
    if (!closeReason.trim()) {setMessage("请填写停用原因");return;}
    run(async ()=>{
      await api(`/customers/${profile.account.id}/disable`,token,{reason:closeReason.trim()});
      setPanel(null);setCloseReason("");setMessage("账号已停用，该客户已退出登录");
      await loadOverview(token);
    });
  }

  async function saveArticle(id, article) {
    let saved = false;
    await run(async ()=>{
      await api(id ? `/content/${id}` : "/content",token,article,id ? "PUT" : "POST");
      saved = true;
      setMessage(id ? "已保存修改" : "已存为草稿");
      await loadOverview(token);
    });
    return saved;
  }

  function moveArticle(id, action) {
    run(async ()=>{
      await api(`/content/${id}/${action}`,token,{});
      setMessage(action === "publish" ? "已发布" : "已撤下");
      await loadOverview(token);
    });
  }

  const closed = profile && overview?.customers.find(row=>row.id===profile.account.id);

  function changeMovementPage(cursors) {
    run(async ()=>{
      const cursor=cursors.at(-1);
      const path=`/customers/${profile.account.id}/funding`;
      const data=await api(path+(cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""),token);
      setProfile({...profile,movements:data});setMovementCursors(cursors);
    });
  }

  function changeOrderPage(offset) {
    run(async ()=>{
      const orders=await api(`/customers/${profile.account.id}/orders?offset=${offset}`,token);
      setProfile({...profile,orders});setReceipt(null);
    });
  }

  const current = sections.find(([id])=>id===section);
  const person = profile && overview?.board.customers.find(row=>row.id===profile.account.id);
  const logins = new Map(overview?.customers.map(row=>[row.id,row.login]));
  const bare = (cents,currency) => money(cents,currency).replace(currency,"").trim();

  const logo = <img src="/brand/login-actinver.png" alt="ACTINVER" width="3840" height="1012"/>;
  if (!session) return <OperationsSignIn submit={signIn} busy={busy} message={message} totpStep={totpStep}/>;

  const choosePanel = name => {setPanel(panel===name?null:name);setAmount("");setReason("");setCloseReason("");setMessage("");};
  const currencyField = <label>币种<select disabled={busy} value={market} onChange={event=>setMarket(event.target.value)}>
    {Object.entries(currencies).map(([code,currency])=><option key={code} value={code}>{currency}</option>)}</select></label>;
  const reasonField = <label>操作原因<input disabled={busy} value={reason} maxLength={200} onChange={event=>setReason(event.target.value)} /></label>;

  const detail = !profile ? <section className={`${styles.card} ${styles.placeholder}`}><p>{busy ? "正在读取…" : "点左边的一个客户，这里显示详细情况。"}</p></section> :
    <section className={`${styles.card} ${styles.drawer}`}>
      <div className={styles.who}>
        <span className={styles.avatar} aria-hidden="true">{profile.account.login.slice(0,2).toUpperCase()}</span>
        <div><h2>{profile.account.login}</h2><small>{marketNames[person?.region] || "地区未记录"} · 注册于 {date(profile.account.created)}</small></div>
        <Tag tone={closed?.disabled != null ? "bad" : "ok"}>{closed?.disabled != null ? "已停用" : "正常"}</Tag>
      </div>
      <div className={styles.tabs} role="tablist">{tabs.map(([id,label])=>
        (id!=="orders" || canSeeOrders) && (id!=="movements" || canSeeFunding) &&
        (id!=="settings" || manageCustomers) &&
        <button type="button" role="tab" key={id} aria-selected={tab===id} onClick={()=>setTab(id)}>{label}{id==="orders" && person ? ` ${person.orders}` : ""}</button>)}</div>

      {tab==="assets" && <div className={styles.stack}>
        <div className={styles.wallets}>{[...profile.account.wallets].sort((a,b)=>Object.values(currencies).indexOf(a.currency)-Object.values(currencies).indexOf(b.currency)).map(row=><dl key={row.market}>
          <dt>{row.currency} 可用</dt><dd className={styles.big}>{bare(row.available,row.currency)}</dd>
          <dd>冻结 {bare(row.cash-row.available,row.currency)}</dd>
          <dd>本金 {bare(row.initial,row.currency)}</dd>
        </dl>)}</div>
        <h3>股票持仓</h3><Empty items={profile.account.positions} text="没有持仓"/>
        {profile.account.positions.length > 0 && <table className={styles.table}><thead><tr><th>股票</th><th className={styles.num}>股数</th><th className={styles.num}>买入成本</th></tr></thead>
          <tbody>{profile.account.positions.map(row=><tr key={row.market+row.symbol}><td>{row.symbol}</td><td className={styles.num}>{row.quantity}</td>
            <td className={styles.num}>{money(row.cost,currencies[row.market])}</td></tr>)}</tbody></table>}
        {closed?.disabled != null && <div className={styles.detail}>
          <p>已停用 · {date(closed.disabled)} · 操作人 {closed.disabled_by ?? "命令行"} · 原因 {closed.disabled_reason}</p>
          <p className={styles.hint}>恢复账号：用运营手册里的 reset-password 命令设置新密码。</p>
        </div>}
        {admin && <div className={styles.actions}>
          {primary && <Button variant="primary" disabled={busy} aria-expanded={panel==="allocate"} onClick={()=>choosePanel("allocate")}>调整初始本金</Button>}
          {primary && <Button disabled={busy} aria-expanded={panel==="reset"} onClick={()=>choosePanel("reset")}>重置某币种</Button>}
          {closed?.disabled == null && <Button variant="sell" disabled={busy} aria-expanded={panel==="disable"} onClick={()=>choosePanel("disable")}>停用账号</Button>}
        </div>}
        {canTrade && closed?.disabled == null && <DelegatedTrade key={profile.account.id} owner={profile.account.id}
          request={productRequest} busy={busy} onChanged={()=>run(async()=>{
            await loadCustomer(profile.account.id);
            await loadOverview(token);
          })}/>}
        {primary && panel==="allocate" && <div className={styles.panel}>
          <p className={styles.hint}>调整会显示在客户资金明细中。</p>
          {currencyField}
          <label>新初始本金<input disabled={busy} value={amount} inputMode="decimal" onChange={event=>setAmount(event.target.value)} /></label>
          {reasonField}
          <Button variant="primary" disabled={busy} onClick={()=>applyCapital("allocate")}>确认调整</Button>
        </div>}
        {primary && panel==="reset" && <div className={styles.panel}>
          {currencyField}{reasonField}
          <p className={styles.hint}>重置 {currencies[market]} 将撤销关联挂单、清空该市场仓位、归档订单并恢复初始本金。</p>
          <Button variant="sell" disabled={busy} onClick={()=>applyCapital("reset")}>确认重置 {currencies[market]}</Button>
        </div>}
        {admin && panel==="disable" && closed?.disabled == null && <div className={styles.panel}>
          <p className={styles.hint}>停用后该客户立即退出登录，无法再登录。</p>
          <label>停用原因<input value={closeReason} maxLength={200} onChange={event=>setCloseReason(event.target.value)}/></label>
          <Button variant="sell" disabled={busy} onClick={disableAccount}>确认停用</Button>
        </div>}
      </div>}

      {tab==="orders" && canSeeOrders && profile.orders && <div className={styles.stack}><Empty items={profile.orders.items} text="没有订单"/>
        <ul className={styles.rows}>{profile.orders.items.map(row=><li key={row.id}>
          <span>{row.side==="sell"?"卖出":"买入"} {row.symbol} <OrderTag status={row.status}/>{row.delegated?" · 代客":""}{row.archived?" 已归档":""}</span>
          <small>成交 {row.filled_qty} / {row.quantity} 股 · {date(row.created)}</small>
          <Button disabled={busy} aria-label={`查看订单回执 ${row.id}`}
            onClick={()=>run(async()=>setReceipt(await api(`/customers/${profile.account.id}/orders/${row.id}`,token)))}>
            查看回执</Button>
        </li>)}</ul>
        <div className={styles.actions}>
          <Button disabled={busy || !profile.orders.offset} onClick={()=>changeOrderPage(profile.orders.offset-10)}>上一页</Button>
          <Button disabled={busy || profile.orders.next_offset==null} onClick={()=>changeOrderPage(profile.orders.next_offset)}>下一页</Button>
        </div>
        {receipt && <div className={styles.detail}><h3>订单回执 · {receipt.order.symbol}</h3>
          <p>{receipt.order.id} · <OrderTag status={receipt.order.status}/>{receipt.order.delegated ? " · 代客下单" : ""}</p>
          {receipt.snapshot && <><p>{feedLabels[receipt.snapshot.quote.source] || receipt.snapshot.quote.source} · {date(receipt.snapshot.quote.asof)}</p>
            {receipt.snapshot.fills.map(fill=><p key={fill.quote_at}>
              {date(fill.created)} · {fill.quantity} 股 × {money(fill.price,currencies[receipt.order.market])} · 报价 {date(fill.quote_at)}
            </p>)}</>}
          {receipt.funding?.legs.map(row=><p key={row.currency}>{row.currency} · 扣款 {money(row.spent,row.currency)}
            {" · "}解冻 {money(row.released,row.currency)} · 剩余冻结 {money(row.reserved-row.spent-row.released,row.currency)}</p>)}
          {canTrade && closed?.disabled == null &&
            <CancelDelegatedTrade key={receipt.order.id} owner={profile.account.id} order={receipt.order}
              request={productRequest} busy={busy} onCancelled={refreshCancelledOrder}/>}
        </div>}
      </div>}

      {tab==="movements" && canSeeFunding && profile.movements && <div className={styles.stack}><Empty items={profile.movements.events}/>
        <ul className={styles.rows}>{profile.movements.events.map(row=><li key={row.id}>
          <span>{activityLabels[row.event] || row.event} · {row.currency}</span><small>{date(row.created)} · {row.reference}</small>
          <span>余额变动 {money(row.cash_delta,row.currency)} · 冻结变动 {money(row.hold_delta,row.currency)}</span>
        </li>)}</ul>
        <div className={styles.actions}>
          <Button disabled={busy || movementCursors.length===1} onClick={()=>changeMovementPage(movementCursors.slice(0,-1))}>上一页</Button>
          <Button disabled={busy || !profile.movements.next_cursor}
            onClick={()=>changeMovementPage([...movementCursors,profile.movements.next_cursor])}>下一页</Button>
        </div>
      </div>}

      {tab==="products" && <>
        {admin && closed?.disabled == null && <div className={styles.actions}>
          <Button onClick={manageCustomerWallet}>管理此客户的量化钱包</Button>
        </div>}
        <ProductRecords products={profile.products} money={money} date={date}/>
      </>}
      {tab==="settings" && manageCustomers && <CustomerSettings key={profile.account.id} owner={profile.account.id}
        request={productRequest} primary={primary} changed={()=>loadOverview(token)}/>}
    </section>;

  const roleTitle = primary ? "总账户总览" : scoped ? "子账户总览" : current[1];
  const cashOverview = (primary || (scoped && canSeeFunding)) && <CashOverview
    request={productRequest} primary={primary} openCustomer={openCustomer} ledger={section==="cash"}/>;
  const RoleHome = primary ? PrimaryHome : DelegateHome;
  return <main className={`${styles.shell} ${styles.app}`} data-ops-role={primary?"primary":scoped?"delegate":"operator"}>
    {mirror && <CustomerMirror key={mirror.id} grant={mirror} close={closeMirror}/>}
    <header className={styles.side}>
      <button className={styles.logo} type="button" aria-label="ACTINVER" onClick={()=>goto("home")}>{logo}</button>
      <span className={styles.railRole}>{primary?"主账号":scoped?"子操作员":"管理员"}</span>
      <nav className={styles.menu} aria-label="后台导航" data-expanded={menuOpen} onKeyDown={event=>{
        if(event.key==="Escape" && menuOpen){
          setMenuOpen(false);
          event.currentTarget.querySelector("[aria-controls='ops-secondary']")?.focus();
        }
      }}>
      <div className={styles.mainNav}>{sections.filter(([id])=>["home","customers",admin?"product-controls":"markets"].includes(id)).map(([id,label,icon])=>
        <button type="button" key={id} data-section={id} aria-pressed={section===id} onClick={()=>goto(id)}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d={icon}/></svg>{label}</button>)}
        <button type="button" aria-expanded={menuOpen} aria-controls="ops-secondary" onClick={()=>setMenuOpen(!menuOpen)}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12h1m6 0h1m6 0h1" strokeLinecap="round"/></svg>更多
        </button>
      </div>
      <div id="ops-secondary" className={styles.secondaryNav} hidden={!menuOpen}>{sections.filter(([id])=>scoped
        ? ["home","customers","markets","totp","requests","invites"].includes(id) || (id==="cash" && canSeeFunding)
        : id==="requests" || id==="subaccounts" || id==="invites" || id==="cash"
          ? primary : admin || id!=="product-controls").map(([id,label,icon])=>
        !["home","customers",admin?"product-controls":"markets"].includes(id) &&
        <button type="button" key={id} data-section={id} aria-pressed={section===id} onClick={()=>goto(id)}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d={icon}/></svg>{label}</button>)}</div></nav>
      <div className={styles.foot}>
        <span>{primary?"主账号":admin?"管理员":scoped?"子操作员":"运营员"}</span>
        <button type="button" disabled={busy} onClick={()=>run(async()=>{try {await api("/logout",token,{});} finally {clearSession();}})}>退出登录</button>
      </div>
    </header>
    <div className={styles.content}>
      <div className={styles.title}><h1>{section==="home"?roleTitle:current[1]}</h1>
        {!["product-controls","subaccounts","cash"].includes(section) && <div className={styles.actions}>
          <input className={styles.search} type="search" aria-label="搜索客户邮箱" placeholder="搜索客户邮箱" value={query}
            onChange={event=>{setQuery(event.target.value);if(section!=="customers") goto("customers");}}/>
          <Button disabled={busy} onClick={()=>run(async()=>{
            await loadOverview(token);
            if(scoped){setProfile(null);setReceipt(null);setTab("assets");}
            else if(profile) await loadCustomer(profile.account.id);
          })}>刷新</Button>
          {section==="home" && manageCustomers
            ? <Button variant="primary" onClick={()=>goto(primary?"subaccounts":"customers",true)}>{primary?"新建子账户":"新增客户"}</Button>
            : manageCustomers && section!=="invites" && <Button onClick={()=>goto("invites")}>查看邀请码</Button>}
        </div>}
      </div>
      {message && <p className={styles.notice} role="status">{message}</p>}

      {section==="home" && (manageCustomers
        ? <RoleHome overview={overview} currency={usageCurrency} selectCurrency={setUsageCurrency}
            goto={goto} openCustomer={openCustomer}
            approvals={<ApprovalPreview api={api} token={token} delegate={scoped} revision={overview} open={id=>goto("requests",id)}/>}>
            {cashOverview}
          </RoleHome>
        : <Home overview={overview} usageCurrency={usageCurrency} setUsageCurrency={setUsageCurrency} goto={goto} openCustomer={openCustomer}/>)}
      {section==="cash" && cashOverview}

      {section==="customers" && <>
        {manageCustomers && <CustomerCreator request={productRequest} primary={primary} initiallyOpen={entry===true} changed={()=>loadOverview(token)}/>}
        <div className={styles.workspace}>
          <CustomerTable customers={overview.board.customers} query={query} selected={profile?.account.id} busy={busy}
            open={openCustomer} openMirror={canMirror ? openMirror : null}/>
          {detail}
        </div>
      </>}

      {section==="invites" && manageCustomers && <section className={styles.card}>
        <h2>客户注册邀请码</h2>
        <Empty items={overview.invites} text="创建子账号后会自动生成邀请码。"/>
        <ul className={styles.rows}>{overview.invites.map(row=><li key={row.id}>
          <span>{row.login} · {row.customers} 位客户</span>
          <label>六位数字邀请码<input value={row.code} readOnly onFocus={event=>event.target.select()}/></label>
          <Tag tone={row.status==="active" ? "ok" : "mute"}>{row.status==="active" ? "可注册" : "已停用"}</Tag>
        </li>)}</ul>
      </section>}

      {section==="content" && <Content items={overview.content} admin={admin} busy={busy} save={saveArticle} move={moveArticle}/>}
      {!scoped && section==="support" && <SupportQueue api={api} token={token} admin={admin} run={run} busy={busy}/>}
      {(primary || scoped) && section==="requests" && <RequestQueue api={api} token={token} run={run} busy={busy} initialId={entry}/>}

      {admin && section==="product-controls" && <ProductControls primary={primary} customers={overview.customers} initialOwner={productOwner}
        request={productRequest} onSessionExpired={clearSession}/>}
      {primary && section==="subaccounts" && <Subaccounts customers={overview.customers} initiallyCreating={entry===true}
        request={productRequest} onSessionExpired={clearSession}/>}
      {section==="totp" && <TotpSettings request={productRequest} onSessionExpired={clearSession}/>}

      {section==="markets" && <>
        <div className={styles.markets}>{[...overview.markets].sort((a,b)=>Object.keys(currencies).indexOf(a.market)-Object.keys(currencies).indexOf(b.market)).map(row=><section key={row.market} className={styles.card}>
          <header className={styles.cardHead}><h2>{marketNames[row.market]} · {currencies[row.market]}</h2>
            <Tag tone={row.failure || ["stale","unavailable"].includes(row.status)?"bad":"ok"}>{healthLabels[row.status]}</Tag></header>
          <dl className={styles.facts}>
            <dt>来源</dt><dd>{feedLabels[row.source]}</dd><dt>最新报价</dt><dd>{date(row.quote_at)}</dd>
            <dt>最近成功刷新</dt><dd>{date(row.last_success_at)}</dd><dt>最后检查</dt><dd>{date(row.checked_at)}</dd>
            {row.failure && <><dt>故障</dt><dd>{faultLabels[row.failure] || row.failure}</dd></>}
          </dl></section>)}</div>
        <p className={styles.hint}>这里是下单成交用的价格状态。客户看到的走势图和新闻来自公开来源，不在此统计。</p>
      </>}

      {section==="audit" && <section className={`${styles.card} ${styles.fill}`}><h2>资金与代客操作记录</h2><Empty items={overview.audit.items}/>
        {overview.audit.items.length > 0 && <div className={styles.scroll}><table className={styles.table}>
          <thead><tr><th>时间</th><th>客户</th><th>操作</th><th>余额变化</th><th>可用变化</th><th>原因</th><th>操作人</th></tr></thead>
          <tbody>{overview.audit.items.map(row=><tr key={row.id}><td>{when(row.created)}</td><td>{logins.get(row.user_id) ?? `#${row.user_id}`}</td>
            <td>{({delegated_order:"代客下单",delegated_cancel:"代客撤单",reset:"重置本金"})[row.action] || "调整本金"} · {currencies[row.market]}</td>
            <td>{row.operation_id ? `${money(row.before_cash,currencies[row.market])} → ${money(row.after_cash,currencies[row.market])}` : "—"}</td>
            <td>{row.operation_id ? `${money(row.before_available,currencies[row.market])} → ${money(row.after_available,currencies[row.market])}` : "—"}</td>
            <td title={row.order_id ?? row.operation_id ?? undefined}>{row.reason ?? "—"}</td><td>{row.actor ?? "历史记录"}</td></tr>)}</tbody></table></div>}
        <div className={styles.actions}>
          <Button disabled={busy || !overview.audit.offset} onClick={()=>run(async()=>setOverview({...overview,
            audit:await api(`/audit?offset=${overview.audit.offset-10}`,token)}))}>上一页</Button>
          <Button disabled={busy || overview.audit.next_offset==null} onClick={()=>run(async()=>setOverview({...overview,
            audit:await api(`/audit?offset=${overview.audit.next_offset}`,token)}))}>下一页</Button>
        </div>
      </section>}
    </div>
  </main>;
}
