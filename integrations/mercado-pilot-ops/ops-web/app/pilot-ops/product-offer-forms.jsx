import { useState } from "react";
import Button from "../../components/button";
import { Confirmation, CurrencyField, CustomerPicker, MarketField, PAGE_SIZE, PageButtons } from "./product-control-fields";
import styles from "./operations.module.css";
import { date, marketNames, money, Tag } from "./views";

const kinds = {fund:"基金",block:"大宗交易",ipo:"IPO"};
const offerStatuses = {draft:"草稿",published:"已发布",paused:"已暂停",withdrawn:"已撤回"};
const applicationStatuses = {pending:"待审核",approved:"已批准",rejected:"已驳回",cancelled:"已撤销"};
const statusTones = {published:"ok",paused:"wait",pending:"wait",approved:"ok",rejected:"bad"};
const changes = {
  publish:["发布","在开放时间内，符合资格的客户可发起申请。"],
  pause:["暂停","暂停接收新申请，已有申请仍可继续审核。"],
  withdraw:["撤回","撤回后停止接收新申请，已有申请仍可继续审核。"],
};
const numericFields = {
  fund:[["nav","单位净值",true],["min_amount","最低认购金额",true],["max_amount","单笔认购上限",true],["capacity","总认购金额",true]],
  block:[["price","每股报价",true],["lot","每手股数"],["max_quantity","单笔股数上限"],["capacity","总股数"]],
  ipo:[["price","每股发行价",true],["max_quantity","单客户申购上限"],["supply","发行总股数"]],
};

function localDate(timestamp) {
  if (timestamp == null) return "";
  const value = new Date(timestamp*1000);
  return new Date(value.getTime()-value.getTimezoneOffset()*60000).toISOString().slice(0,19);
}

function integer(raw, isMoney) {
  const pattern = isMoney ? /^(?:\d+(?:\.\d{1,2})?|\.\d{1,2})$/ : /^\d+$/;
  if (!pattern.test(raw)) return null;
  const [whole, fraction=""] = raw.split(".");
  const value = isMoney ? Number(whole)*100 + Number(fraction.padEnd(2,"0")) : Number(whole);
  return Number.isSafeInteger(value) && value > 0 ? value : null;
}

function offerName(row) {
  return row.title?.["es-MX"] || row.title?.["ro-RO"] || row.id;
}

function Amount({field, label, isMoney, value, max, disabled}) {
  return <label>{label}<input name={field} type="number" required disabled={disabled}
    min={isMoney ? "0.01" : "1"} step={isMoney ? "0.01" : "1"} max={max}
    defaultValue={value == null ? undefined : isMoney ? (value/100).toFixed(2) : value}/></label>;
}

function TimeField({field, label, value, disabled}) {
  return <label>{label}<input name={field} type="datetime-local" step="1" defaultValue={localDate(value)}
    required disabled={disabled}/></label>;
}

function OfferForm({kind, row, identifier, customers, busy, persist, cancel}) {
  const [selected,setSelected] = useState(row?.customer_ids ?? []);
  const [audience,setAudience] = useState(false);
  const [error,setError] = useState("");
  const [clearPassword,setClearPassword] = useState(false);
  const [tiers,setTiers] = useState(()=>(row?.tiers ?? []).map((tier,index)=>({...tier,key:`old-${index}`})));
  const labels = new Map(customers.map(customer=>[customer.id,customer.login]));
  const fields = numericFields[kind];

  function save(event) {
    event.preventDefault();
    const entries = new FormData(event.currentTarget);
    const title = {"es-MX":entries.get("title_es").trim(),"ro-RO":entries.get("title_ro").trim()};
    if (!title["es-MX"] || !title["ro-RO"]) {
      setError("请填写西班牙语和罗马尼亚语名称。");
      return;
    }
    const body = {id:identifier, title, customer_ids:selected, min_vip_level:Number(entries.get("min_vip_level"))};
    if (kind === "block") {
      body.market = entries.get("market");
      body.symbol = entries.get("symbol").trim().toUpperCase();
      if (!body.symbol) {
        setError("请填写股票代码。");
        return;
      }
    } else {
      body.currency = entries.get("currency");
      if (kind === "ipo") {
        const symbol = entries.get("symbol").trim().toUpperCase();
        if (symbol) body.symbol = symbol;
      }
    }
    for (const [field,label,isMoney] of fields) {
      body[field] = integer(entries.get(field),isMoney);
      if (body[field] == null) {
        setError(`${label}请输入有效的正数${isMoney ? "，最多两位小数" : "，限整数"}。`);
        return;
      }
    }
    if (kind === "fund" && tiers.length) {
      body.tiers = tiers.map(({key})=>({
        principal:integer(entries.get(`principal-${key}`),true),
        days:integer(entries.get(`days-${key}`),false),
        profit_bps:Math.round(Number(entries.get(`profit-${key}`))*100),
      }));
      if (body.tiers.some(tier=>tier.principal == null || tier.days == null || tier.profit_bps<0 || tier.profit_bps>10000)) {
        setError("请核对定期档位金额、持有天数和到期收益比例。");
        return;
      }
    }
    if (kind === "block") {
      const password = entries.get("participation_password");
      if (clearPassword) {
        body.participation_password = null;
      } else if (password) {
        if (Array.from(password.trim()).length < 6) {
          setError("参与密码至少需要 6 个字符。");
          return;
        }
        body.participation_password = password;
      }
      body.holding_days = Number(entries.get("holding_days"));
      const reference = entries.get("reference_price");
      body.discount_bps = Math.round(Number(entries.get("discount"))*100);
      if (reference) {
        body.reference_price = integer(reference,true);
        if (body.reference_price == null) {
          setError("请核对参考价。");
          return;
        }
        body.price = Math.floor((body.reference_price*(10000-body.discount_bps)+5000)/10000);
      }
    }
    const timeFields = kind === "ipo" ? ["opens","closes","allocates"] : ["opens","closes"];
    for (const field of timeFields) body[field] = new Date(entries.get(field)).getTime()/1000;
    if (timeFields.some(field=>!Number.isSafeInteger(body[field])) || body.opens >= body.closes) {
      setError("请核对开放时间和截止时间，截止时间须晚于开放时间。");
      return;
    }
    if (kind === "ipo" && body.allocates < body.closes) {
      setError("最早配售时间须在截止时间或之后。");
      return;
    }
    setError("");
    persist(body);
  }

  return <form className={styles.panel} onSubmit={save}>
    <h3>{row ? `编辑 ${offerName(row)}` : `新建${kinds[kind]}草稿`}</h3>
    {error && <p className={styles.notice} role="alert">{error}</p>}
    <div className={styles.controlFields}>
      <label>西班牙语名称<input name="title_es" maxLength={160} required defaultValue={row?.title?.["es-MX"]} disabled={busy}/></label>
      <label>罗马尼亚语名称<input name="title_ro" maxLength={160} required defaultValue={row?.title?.["ro-RO"]} disabled={busy}/></label>
      <label>最低 VIP 等级<select name="min_vip_level" defaultValue={row?.min_vip_level ?? 0} disabled={busy}>
        <option value={0}>不限</option>
        {Array.from({length:9},(_,index)=><option key={index+1} value={index+1}>VIP {index+1}</option>)}
      </select></label>
      {kind === "block" ? <>
        <MarketField defaultValue={row?.market} disabled={busy}/>
        <label>股票代码<input name="symbol" required defaultValue={row?.symbol} maxLength={12} disabled={busy}/></label>
      </> : <CurrencyField defaultValue={row?.currency} disabled={busy}/>}
      {kind === "ipo" && <label>获配后入持仓的股票代码<input name="symbol" defaultValue={row?.symbol}
        maxLength={12} pattern="[A-Za-z0-9]{1,12}" required={!row || !!row.symbol} disabled={busy}/></label>}
      {fields.map(([field,label,isMoney])=><Amount key={field} field={field} label={label}
        isMoney={isMoney} value={row?.[field]} disabled={busy}/>)}
      {kind === "block" && <>
        <label>参考价（可选）<input name="reference_price" type="number" min="0.01" step="0.01" disabled={busy}
          defaultValue={row?.reference_price == null ? "" : (row.reference_price/100).toFixed(2)}/></label>
        <label>折扣 %<input name="discount" type="number" required min="0" max="99.99" step="0.01"
          defaultValue={(row?.discount_bps ?? 0)/100} disabled={busy}/></label>
        <label>成交后锁定天数<input name="holding_days" type="number" required min="0" max="3650" step="1"
          defaultValue={row?.holding_days ?? 0} disabled={busy}/></label>
        {!clearPassword && <label>{row?.participation_password_required ? "更换参与密码（留空保留）" : "参与密码（可选）"}
          <input name="participation_password" type="password" autoComplete="new-password" minLength={6}
            maxLength={128} disabled={busy}/></label>}
        {row?.participation_password_required && <label>清除参与密码
          <input type="checkbox" checked={clearPassword} disabled={busy}
            onChange={event=>setClearPassword(event.target.checked)}/></label>}
      </>}
      <TimeField field="opens" label="开放时间" value={row?.opens} disabled={busy}/>
      <TimeField field="closes" label="截止时间" value={row?.closes} disabled={busy}/>
      {kind === "ipo" && <TimeField field="allocates" label="最早配售时间" value={row?.allocates} disabled={busy}/>}
    </div>
    {kind === "block" && <p className={styles.hint}>填入参考价时，按折扣自动计算每股报价。</p>}
    {kind === "fund" && <div className={styles.stack}>
      <Button disabled={busy || tiers.length>=12} onClick={()=>setTiers(values=>[...values,{key:crypto.randomUUID()}])}>添加定期档位</Button>
      {tiers.map(({key,principal,days,profit_bps},index)=><fieldset key={key} className={styles.controlFields}>
        <legend>第 {index+1} 档</legend>
        <Amount field={`principal-${key}`} label="认购本金" value={principal} isMoney disabled={busy}/>
        <Amount field={`days-${key}`} label="持有天数" value={days} max={3650} disabled={busy}/>
        <label>到期测算收益率 %<input name={`profit-${key}`} type="number" required min="0" max="100"
          step="0.01" disabled={busy} defaultValue={profit_bps == null ? 0 : profit_bps/100}/></label>
        <Button disabled={busy} onClick={()=>setTiers(values=>values.filter(tier=>tier.key!==key))}>移除该档</Button>
      </fieldset>)}
    </div>}
    <p className={styles.hint}>时间按此设备的本地时区填写。</p>
    <div className={styles.actions}>
      <span>{selected.length ? `已选 ${selected.length} 位客户` : "适用于全部试用客户"}</span>
      <Button disabled={busy} aria-expanded={audience} onClick={()=>setAudience(value=>!value)}>选择适用客户</Button>
    </div>
    {selected.length > 0 && <div className={styles.actions}>{selected.map(id=><Button key={id} className={styles.wrapButton}
      disabled={busy} onClick={()=>setSelected(values=>values.filter(value=>value!==id))}>移除 {labels.get(id) ?? `#${id}`}</Button>)}</div>}
    {audience && <CustomerPicker customers={customers.filter(customer=>customer.disabled == null)}
      selected={selected} disabled={busy} toggle={id=>setSelected(values=>values.includes(id)
        ? values.filter(value=>value!==id) : [...values,id])}/>}
    <div className={styles.actions}>
      <Button type="submit" variant="primary" disabled={busy}>{row ? "保存修改" : "保存草稿"}</Button>
      <Button disabled={busy} onClick={cancel}>取消</Button>
    </div>
  </form>;
}

function OfferDetails({kind, row}) {
  const limit = kind === "fund" ? money(row.remaining,row.currency) : `${row.remaining ?? "—"} 股`;
  return <>
    <small>{row.title?.["ro-RO"]} · {row.id}</small>
    <small>{date(row.opens)} 至 {date(row.closes)}</small>
    <span>
      {kind === "fund" && (row.tiers?.length ? `定期基金 · ${row.tiers.length} 档` : `净值 ${money(row.nav,row.currency)}`)}
      {kind === "block" && `${marketNames[row.market] ?? row.market} · ${row.symbol} · ${money(row.price,row.currency)}/股${row.holding_days ? ` · 锁定 ${row.holding_days} 天` : ""}${row.participation_password_required ? " · 需参与密码" : ""}`}
      {kind === "ipo" && `${row.symbol ? `${row.symbol} · ` : ""}发行价 ${money(row.price,row.currency)}/股 · ${date(row.allocates)} 起可配售`}
      {" · "}剩余 {limit} · {row.customer_ids?.length ? `指定 ${row.customer_ids.length} 位客户` : "全部试用客户"}
    </span>
  </>;
}

export function ManagedOffers({kind, items, customers, offset, pickPage, busy, submit}) {
  const [editor,setEditor] = useState(null);
  const [transition,setTransition] = useState(null);
  const rows = items ?? [];
  const {visible, pager, firstPage} = useOfferPages(rows,offset,pickPage);
  const canChooseAction = !busy && !editor && !transition;

  return <section className={styles.card}>
    <header className={styles.cardHead}>
      <h2>{kinds[kind]}产品</h2>
      <Button variant="primary" disabled={!canChooseAction || !items}
        onClick={()=>setEditor({id:crypto.randomUUID()})}>新建{kinds[kind]}</Button>
    </header>
    {editor && <OfferForm kind={kind} row={editor.row} identifier={editor.id} customers={customers} busy={busy}
      cancel={()=>setEditor(null)} persist={async body=>{
        if (await submit("save",body,editor.row ? "已保存产品修改" : "已保存产品草稿")) {
          if (!editor.row) firstPage();
          setEditor(null);
        }
      }}/>}
    {items?.length === 0 && <p className={styles.empty}>{offset ? "本页暂无产品" : "暂无运营创建的产品"}</p>}
    <ul className={styles.rows}>
      {visible.map(row=><li className={styles.controlRow} key={row.id}>
        <div className={styles.cardHead}><h3>{offerName(row)}</h3><Tag tone={statusTones[row.status]}>{offerStatuses[row.status] ?? row.status}</Tag></div>
        <OfferDetails kind={kind} row={row}/>
        <div className={styles.actions}>
          {["draft","paused"].includes(row.status) && <Button disabled={!canChooseAction} onClick={()=>setEditor({row,id:row.id})}>编辑</Button>}
          {["draft","paused"].includes(row.status) && <Button disabled={!canChooseAction} variant="primary"
            onClick={()=>setTransition({row,action:"publish"})}>发布</Button>}
          {row.status === "published" && <Button disabled={!canChooseAction}
            onClick={()=>setTransition({row,action:"pause"})}>暂停</Button>}
          {["draft","published","paused"].includes(row.status) && <Button disabled={!canChooseAction}
            onClick={()=>setTransition({row,action:"withdraw"})}>撤回</Button>}
        </div>
        {transition?.row.id === row.id && <Confirmation title={`${changes[transition.action][0]} ${offerName(row)}`}
          label={`确认${changes[transition.action][0]}`} context={changes[transition.action][1]}
          busy={busy} danger={transition.action==="withdraw"} cancel={()=>setTransition(null)} submit={async()=>{
            const {action} = transition;
            if (await submit(action,{id:row.id},`已${changes[action][0]} ${offerName(row)}`)) setTransition(null);
          }}/>}
      </li>)}
    </ul>
    <PageButtons {...pager} disabled={Boolean(editor || transition) || busy} label="产品分页"/>
  </section>;
}

const API_BATCH = 100;
const PAGES_PER_BATCH = Math.ceil(API_BATCH/PAGE_SIZE);

function useOfferPages(rows, offset, pickPage) {
  const [page,setPage] = useState(0);
  const batchStart = offset/API_BATCH*PAGES_PER_BATCH;

  function change(globalPage) {
    const next = globalPage-batchStart;
    if (next < 0) {
      setPage(PAGES_PER_BATCH-1);
      pickPage(offset-API_BATCH);
    } else if (next >= PAGES_PER_BATCH) {
      setPage(0);
      pickPage(offset+API_BATCH);
    } else {
      setPage(next);
    }
  }

  function firstPage() {
    setPage(0);
    if (offset) pickPage(0);
  }

  return {
    visible:rows.slice(page*PAGE_SIZE,(page+1)*PAGE_SIZE),
    pager:{page:batchStart+page, next:rows.length > (page+1)*PAGE_SIZE || rows.length===API_BATCH, change},
    firstPage,
  };
}

export function Applications({items, customers, offset, pickPage, busy, submit}) {
  const [current,setCurrent] = useState(null);
  const {visible, pager} = useOfferPages(items ?? [],offset,pickPage);
  const logins = new Map(customers.map(customer=>[customer.id,customer.login]));

  return <section className={styles.card}>
    <h2>产品申请</h2>
    {items?.length === 0 && <p className={styles.empty}>本页暂无申请</p>}
    <ul className={styles.rows}>
      {visible.map(row=>{
        const key = `${row.kind}:${row.id}`;
        const requested = row.kind === "fund" ? money(row.requested,row.currency) : `${row.requested} 股`;
        const subject = logins.get(row.user_id) ?? `客户 #${row.user_id}`;
        const approving = current?.action === "approve";
        return <li className={styles.controlRow} key={key}>
          <div className={styles.cardHead}><h3>{kinds[row.kind] ?? row.kind} · {subject}</h3>
            <Tag tone={statusTones[row.status]}>{applicationStatuses[row.status] ?? row.status}</Tag></div>
          <span>申请 {requested}{row.kind === "ipo" && row.status === "approved" ? ` · 获配 ${row.allocated} 股` : ""} · {date(row.created)}</span>
          <small>产品 {row.offer_id} · 申请 {row.id}</small>
          {row.reason && <small>审核备注 {row.reason}</small>}
          {row.status === "pending" && <div className={styles.actions}>
            <Button variant="primary" disabled={busy || Boolean(current)} onClick={()=>setCurrent({key,action:"approve"})}>
              {row.kind === "ipo" ? "配售" : "批准"}</Button>
            <Button disabled={busy || Boolean(current)} onClick={()=>setCurrent({key,action:"reject"})}>驳回</Button>
          </div>}
          {current?.key === key && <Confirmation title={`${approving ? "审核" : "驳回"} ${subject} 的申请`}
            label={approving ? row.kind === "ipo" ? "确认配售" : "确认批准" : "确认驳回"} busy={busy}
            danger={!approving} cancel={()=>setCurrent(null)}
            context={approving ? row.kind === "ipo" ? "按实际配售股数结算，未获配的部分即时解冻。" : "批准后按这笔申请的冻结金额结算。" : "驳回后释放这笔申请冻结的练习余额。"}
            submit={async fields=>{
              const body = {kind:row.kind,id:row.id};
              const reason = fields.get("reason").trim();
              if (reason) body.reason = reason;
              if (approving && row.kind === "ipo") body.quantity = Number(fields.get("quantity"));
              if (await submit(current.action,body,approving ? "申请已审核并结算" : "申请已驳回")) setCurrent(null);
            }}>
            {approving && row.kind === "ipo" && <Amount field="quantity" label="配售股数" max={row.requested} disabled={busy}/>}
            <label>审核备注<input name="reason" maxLength={200} disabled={busy}/></label>
          </Confirmation>}
        </li>;
      })}
    </ul>
    <PageButtons {...pager} disabled={busy || Boolean(current)} label="申请分页"/>
  </section>;
}
