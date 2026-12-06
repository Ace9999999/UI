import {useEffect, useState} from "react";
import Button from "../../components/button";
import {Confirmation, CustomerPicker, PageButtons, PAGE_SIZE} from "./product-control-fields";
import styles from "./operations.module.css";
import finance from "./account-finance.module.css";

const permissionLabels = {
  funding: "查看资金流水",
  orders: "查看订单与回执",
  trade: "代客下单",
};
const defaultPermissions = ["funding", "orders", "trade"];

export default function Subaccounts({customers, request, onSessionExpired, initiallyCreating = false}) {
  const [accounts, setAccounts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(initiallyCreating ? {action:"create"} : null);
  const [selected, setSelected] = useState([]);
  const [permissions, setPermissions] = useState(initiallyCreating ? defaultPermissions : []);
  const [credential, setCredential] = useState(null);
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [activeId, setActiveId] = useState(null);

  useEffect(()=>{
    let active = true;
    request("/subaccounts").then(items=>{if(active) setAccounts(items);}).catch(failure=>{
      if (!active) return;
      if (failure.message === "session_expired") onSessionExpired();
      else setError(failure.message);
    }).finally(()=>{if(active) setLoading(false);});
    return ()=>{active=false;};
  },[request,onSessionExpired]);

  function edit(action, row) {
    setCredential(null);
    setError("");
    setEditing({action, row});
    setSelected(row?.customer_ids ?? []);
    setPermissions(row?.permissions ?? defaultPermissions);
  }

  async function save(values) {
    const {action,row} = editing;
    const path = row ? "/subaccounts/" + row.id : "/subaccounts";
    setBusy(true);
    setError("");
    try {
      let item;
      if (action === "create") item = await request(path,{login:values.get("login"),customer_ids:selected,permissions});
      if (action === "assign") item = await request(path,{customer_ids:selected},"PATCH");
      if (action === "permissions") item = await request(path,{permissions},"PATCH");
      if (action === "toggle") item = await request(path,{enabled:!row.enabled},"PATCH");
      if (action === "password") item = await request(path+"/reset-password",{});
      if (action === "totp") item = await request(path+"/reset-totp",{});
      const {initial_password, totp, ...account} = item;
      if (initial_password || totp) setCredential({login:account.login ?? row.login, password:initial_password,
        code:account.invite_code, totp});
      if (action === "create") {
        setAccounts(items=>[account,...items]);
        setActiveId(account.id);
        setSearch("");
        setFilter("all");
        setPage(0);
      } else if (!["password","totp"].includes(action)) {
        setAccounts(items=>items.map(previous=>previous.id===row.id ? account : previous));
      }
      setEditing(null);
    } catch (failure) {
      if (failure.message === "session_expired") onSessionExpired();
      else setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  const actions = {create:"创建运营子账户",assign:"修改客户范围",permissions:"修改权限",
    toggle:editing?.row?.enabled?"停用子账户":"恢复子账户",password:"重设子账户密码",totp:"重设后台 2FA"};
  const toggle = id => setSelected(ids=>ids.includes(id) ? ids.filter(value=>value!==id) : [...ids,id]);
  const togglePermission = key => setPermissions(keys=>keys.includes(key) ? keys.filter(value=>value!==key) : [...keys,key]);
  const enabledCount = accounts.filter(row=>row.enabled).length;
  const matched = accounts.filter(row=>
    (filter==="all" || row.enabled===(filter==="enabled")) &&
    row.login.toLowerCase().includes(search.trim().toLowerCase()));
  const visible = matched.slice(page*PAGE_SIZE,(page+1)*PAGE_SIZE);
  const active = visible.find(row=>row.id===activeId) ?? visible[0];
  return <section className={finance.screen} aria-label="运营子账户管理">
    <div className={styles.cardHead}><h2>运营子账户</h2>
      <Button variant="primary" disabled={loading || busy || Boolean(editing)} onClick={()=>edit("create")}>创建运营子账户</Button>
    </div>
    {!loading && !error && <dl className={finance.metrics} aria-label="子账户统计">
      <div><dt>运营子账户</dt><dd>{accounts.length}</dd></div>
      <div><dt>可登录</dt><dd>{enabledCount}</dd></div>
      <div><dt>已停用</dt><dd>{accounts.length-enabledCount}</dd></div>
      <div><dt>已分配客户</dt><dd>{new Set(accounts.flatMap(row=>row.customer_ids)).size}</dd></div>
    </dl>}
    {loading && <p role="status">读取中…</p>}
    {error && <p role="alert" className={styles.notice}>{error}</p>}
    {credential && <div className={styles.panel} role="status">
      <p>{credential.login}</p>
      {credential.password && <label>初始后台密码<input value={credential.password} readOnly onFocus={event=>event.target.select()}/></label>}
      {credential.code && <label>客户注册邀请码<input value={credential.code} readOnly onFocus={event=>event.target.select()}/></label>}
      {credential.totp && <>
        <label>后台 2FA 密钥<input value={credential.totp.secret} readOnly onFocus={event=>event.target.select()}/></label>
        <p className={styles.hint}>把密钥录入身份验证器。子账户登录后台时输入动态验证码。</p>
      </>}
      <Button onClick={()=>setCredential(null)}>关闭凭据显示</Button>
    </div>}
    {editing && <Confirmation title={actions[editing.action]} label="确认" busy={busy}
      context={["password","totp"].includes(editing.action) ? "重设后，账号现有会话立即失效。" : editing.row?.login}
      cancel={()=>setEditing(null)} submit={save}>
      {editing.action==="create" && <label>登录邮箱或手机号<input name="login" required maxLength={190}/></label>}
      {["create","assign"].includes(editing.action) && <>
        <p className={styles.hint}>已分配 {selected.length} 位客户。没有分配时，子账户无法查看客户数据。</p>
        <CustomerPicker customers={customers} selected={selected} toggle={toggle} disabled={busy}/>
      </>}
      {["create", "permissions"].includes(editing.action) && <>
        <p className={styles.hint}>权限适用于该子账户已分配的客户。</p>
        <div className={styles.actions} role="group" aria-label="子账户权限">
          {Object.entries(permissionLabels).map(([key, label])=><Button key={key}
            aria-pressed={permissions.includes(key)} variant={permissions.includes(key) ? "primary" : "neutral"}
            disabled={busy} onClick={()=>togglePermission(key)}>{label}</Button>)}
        </div>
      </>}
    </Confirmation>}
    {!loading && <div className={finance.split}>
      <section className={finance.panel} aria-labelledby="subaccount-list">
        <div className={finance.panelHeading}><h3 id="subaccount-list">子账户列表</h3><span>{matched.length} 个账户</span></div>
        <div className={finance.filters}>
          <input type="search" aria-label="搜索子账户" placeholder="邮箱或手机号" value={search}
            onChange={event=>{setSearch(event.target.value);setPage(0);}}/>
          <select aria-label="子账户状态" value={filter} onChange={event=>{setFilter(event.target.value);setPage(0);}}>
            <option value="all">全部状态</option><option value="enabled">可登录</option><option value="disabled">已停用</option>
          </select>
        </div>
        {visible.length ? <ul className={finance.accountList}>
          {visible.map(row=><li key={row.id}><button type="button" aria-pressed={active?.id===row.id} onClick={()=>setActiveId(row.id)}>
            <span className={finance.accountName}>{row.login}<small>{row.customer_ids.length} 位客户</small></span>
            <span className={row.enabled ? finance.positive : finance.muted}>{row.enabled ? "可登录" : "已停用"}</span>
          </button></li>)}
        </ul> : !error && <p className={styles.empty}>{accounts.length ? "暂无符合条件的子账户。" : "暂无运营子账户。"}</p>}
        <PageButtons page={page} next={(page+1)*PAGE_SIZE<matched.length} change={setPage} label="子账户分页" disabled={busy}/>
      </section>
      {active && <section className={finance.panel} aria-labelledby="subaccount-detail">
        <div className={finance.panelHeading}><h3 id="subaccount-detail">账户详情</h3>
          <span className={active.enabled ? finance.positive : finance.muted}>{active.enabled ? "可登录" : "已停用"}</span></div>
        <p className={finance.detailName}>{active.login}</p>
        <dl className={finance.details}>
          <div><dt>分配客户</dt><dd>{active.customer_ids.length} 位</dd></div>
          <div><dt>客户注册邀请码</dt><dd>{active.invite_code || "—"}</dd></div>
          <div><dt>权限</dt><dd>{active.permissions.length ? active.permissions.map(key=>permissionLabels[key]).join(" · ") : "未授予额外权限"}</dd></div>
        </dl>
        <div className={styles.actions}>
          <Button disabled={Boolean(editing)} onClick={()=>edit("assign",active)}>修改客户范围</Button>
          <Button disabled={Boolean(editing)} onClick={()=>edit("permissions",active)}>修改权限</Button>
          <Button disabled={Boolean(editing)} onClick={()=>edit("toggle",active)}>{active.enabled ? "停用" : "恢复"}</Button>
          <Button disabled={Boolean(editing)} onClick={()=>edit("password",active)}>重设密码</Button>
          <Button disabled={Boolean(editing)} onClick={()=>edit("totp",active)}>重设后台 2FA</Button>
        </div>
      </section>}
    </div>}
  </section>;
}
