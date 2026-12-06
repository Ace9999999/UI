import { useState } from "react";
import Button from "../../components/button";
import { Confirmation, CustomerPicker, MarketField, PAGE_SIZE, PageButtons } from "./product-control-fields";
import styles from "./operations.module.css";
import { date, marketNames, money, Tag } from "./views";

const stockLabels = {listed:"已上架",paused:"暂停买入",delisted:"已下架"};
const stockChanges = {
  publish:["上架","标的将出现在客户股票目录，买单仍需通过行情和风控校验。"],
  pause:["暂停买入","标的仍在客户目录，暂停接收新买单。客户可卖出现有持仓，已接受的挂单继续按原规则处理。"],
  withdraw:["下架","标的从普通目录隐藏，停止接收新买单。客户可卖出现有持仓，已接受的挂单继续按原规则处理。"],
};
const walletLabels = {default:"沿用平台设置",open:"已开通",restricted:"限制划入",closed:"已关闭"};
const walletChanges = {
  open:["开通","此客户可以向该币种的量化钱包划入练习余额。"],
  pause:["限制划入","停止接受新划入，客户仍可把已有余额划回主钱包。"],
  close:["关闭","关闭前须将余额全部划回主钱包。"],
};
const tones = {listed:"ok",paused:"wait",delisted:"mute",open:"ok",restricted:"wait",closed:"mute"};
const stockKey = row=>`${row.market}:${row.symbol}`;

export function StockControls({items, busy, submit, merchantOnly = false}) {
  const [market,setMarket] = useState("");
  const [query,setQuery] = useState("");
  const [page,setPage] = useState(0);
  const [current,setCurrent] = useState(null);
  const [adding,setAdding] = useState(false);
  const term = query.trim().toLowerCase();
  const rows = (items ?? []).filter(row=>(!merchantOnly || row.operator_added) && (!market || row.market === market)
    && [row.symbol,row.name].some(text=>text.toLowerCase().includes(term)));
  const addTitle = merchantOnly ? "新增商家股票" : "新增参考标的";
  const locked = busy || Boolean(current) || adding;
  return <section className={styles.card}>
    <div className={styles.cardHead}><h2>{merchantOnly ? "商家股票" : "股票目录"}</h2>
      <Button disabled={locked} onClick={()=>setAdding(true)}>{addTitle}</Button></div>
    {adding && <Confirmation title={addTitle} label="保存标的" busy={busy}
      context="输入参考价。保存后，需另行上架，客户才能看到。"
      cancel={()=>setAdding(false)} submit={async values=>{
        const symbol=String(values.get("symbol")).trim().toUpperCase();
        const value=String(values.get("price"));
        const [whole, fraction=""] = value.split(".");
        const price = Number(whole)*100 + Number(fraction.padEnd(2,"0"));
        const assetType = values.get("asset_type");
        if (await submit("save",{market:values.get("market"),symbol,name:values.get("name"),
          exchange:values.get("exchange"),price,...(assetType === "commodity_etf" ? {asset_type:assetType} : {})},`${symbol} 已保存`)) {
          setMarket("");setQuery(symbol);setPage(0);setAdding(false);
        }
      }}>
      <div className={styles.controlFields}>
        <MarketField defaultValue={market || "US"} disabled={busy}/>
        <label>标的类别<select name="asset_type" defaultValue="stock" disabled={busy}>
          <option value="stock">股票</option><option value="commodity_etf">商品 ETF</option>
        </select></label>
        <label>股票代码<input name="symbol" pattern="[A-Za-z0-9]{1,12}" required maxLength={12}/></label>
        <label>股票名称<input name="name" required maxLength={80}/></label>
        <label>交易所<input name="exchange" required maxLength={32}/></label>
        <label>参考价<input name="price" inputMode="decimal" required pattern="[0-9]{1,7}(\.[0-9]{1,2})?"/></label>
      </div>
    </Confirmation>}
    <div className={styles.controlFields}>
      <label>市场<select aria-label="筛选股票市场" value={market} disabled={Boolean(current)}
        onChange={event=>{setMarket(event.target.value);setPage(0);}}>
        <option value="">全部市场</option>
        {Object.entries(marketNames).map(([code,name])=><option key={code} value={code}>{name}</option>)}
      </select></label>
      <label>搜索股票代码或名称<input type="search" value={query} disabled={Boolean(current)}
        onChange={event=>{setQuery(event.target.value);setPage(0);}}/></label>
    </div>
    {items && !rows.length && <p className={styles.empty}>{merchantOnly && !market && !term ? "暂无商家股票" : "没有符合条件的标的"}</p>}
    <ul className={styles.rows}>
      {rows.slice(page*PAGE_SIZE,(page+1)*PAGE_SIZE).map(row=><li className={styles.controlRow} key={stockKey(row)}>
        <div className={styles.cardHead}><h3>{row.symbol} · {row.name}</h3><Tag tone={tones[row.status]}>{stockLabels[row.status] ?? row.status}</Tag></div>
        <small>{marketNames[row.market] ?? row.market} · {row.exchange}{row.asset_type === "commodity_etf" ? " · 商品 ETF" : ""}{row.operator_added ? " · 自定义标的" : ""}{row.updated != null ? ` · 更新于 ${date(row.updated)}` : ""}</small>
        <div className={styles.actions}>
          {row.status !== "listed" && <Button variant="primary" disabled={locked}
            onClick={()=>setCurrent({key:stockKey(row),action:"publish"})}>上架</Button>}
          {row.status === "listed" && <Button disabled={locked} onClick={()=>setCurrent({key:stockKey(row),action:"pause"})}>暂停买入</Button>}
          {row.status !== "delisted" && <Button disabled={locked} onClick={()=>setCurrent({key:stockKey(row),action:"withdraw"})}>下架</Button>}
          {row.operator_added && <Button disabled={locked}
            onClick={()=>setCurrent({key:stockKey(row),action:"classify"})}>修改标的类别</Button>}
        </div>
        {current?.key === stockKey(row) && current.action==="classify" && <Confirmation
          title={`修改 ${row.symbol} 标的类别`} label="保存标的类别" busy={busy} cancel={()=>setCurrent(null)}
          submit={async values=>{
            if (await submit("save",{market:row.market,symbol:row.symbol,asset_type:values.get("asset_type")},
              `${row.symbol} 已更新类别`)) setCurrent(null);
          }}>
          <label>标的类别<select name="asset_type" defaultValue={row.asset_type ?? "stock"} disabled={busy}>
            <option value="stock">股票</option><option value="commodity_etf">商品 ETF</option>
          </select></label>
        </Confirmation>}
        {current?.key === stockKey(row) && current.action!=="classify" && <Confirmation
          title={`${stockChanges[current.action][0]} ${row.symbol}`} context={stockChanges[current.action][1]}
          label={`确认${stockChanges[current.action][0]}`} danger={current.action==="withdraw"} busy={busy}
          cancel={()=>setCurrent(null)} submit={async()=>{
            const {action} = current;
            if (await submit(action,{market:row.market,symbol:row.symbol},`${row.symbol} 已执行${stockChanges[action][0]}`)) setCurrent(null);
          }}/>}
      </li>)}
    </ul>
    <PageButtons page={page} next={(page+1)*PAGE_SIZE < rows.length} change={setPage} disabled={locked} label="股票分页"/>
  </section>;
}

export function WalletControls({items, customers, owner, pickOwner, busy, pending, submit}) {
  const [current,setCurrent] = useState(null);
  const [selecting,setSelecting] = useState(false);
  const customer = customers.find(row=>row.id === owner);
  const subject = customer?.login ?? `客户 #${owner}`;
  const locked = busy || Boolean(current) || customer?.disabled != null;

  return <section className={styles.card}>
    <div className={styles.cardHead}>
      <h2>客户量化钱包</h2>
      {owner != null && <Button disabled={pending || Boolean(current)} aria-expanded={selecting}
        onClick={()=>setSelecting(value=>!value)}>{selecting ? "收起客户搜索" : "更换客户"}</Button>}
    </div>
    {(owner == null || selecting) && <CustomerPicker customers={customers.filter(row=>row.disabled == null)}
      selected={owner == null ? [] : [owner]} disabled={pending || Boolean(current)} toggle={id=>{
        pickOwner(id);
        setSelecting(false);
      }}/>}
    {owner != null && <div className={styles.detail}>
      <h3>{subject}</h3>
      <ul className={styles.rows}>
        {items?.map(row=><li className={styles.controlRow} key={row.currency}>
          <div className={styles.cardHead}><h3>{row.currency}</h3><Tag tone={tones[row.status]}>{walletLabels[row.status] ?? row.status}</Tag></div>
          <span>量化余额 {money(row.allocated,row.currency)}</span>
          {row.updated != null && <small>更新于 {date(row.updated)}</small>}
          <div className={styles.actions}>
            {row.status !== "open" && <Button variant="primary" disabled={locked}
              onClick={()=>setCurrent({currency:row.currency,action:"open"})}>开通</Button>}
            {["default","open"].includes(row.status) && <Button disabled={locked}
              onClick={()=>setCurrent({currency:row.currency,action:"pause"})}>限制划入</Button>}
            {row.status !== "closed" && <Button disabled={locked || row.allocated !== 0}
              onClick={()=>setCurrent({currency:row.currency,action:"close"})}>关闭</Button>}
          </div>
          {row.allocated !== 0 && <small>客户划回全部余额后可关闭。</small>}
          {current?.currency === row.currency && <Confirmation title={`${walletChanges[current.action][0]} ${subject} 的 ${row.currency} 钱包`}
            context={walletChanges[current.action][1]} label={`确认${walletChanges[current.action][0]}`}
            busy={busy || (current.action==="close" && row.allocated !== 0)} danger={current.action==="close"}
            cancel={()=>setCurrent(null)} submit={async()=>{
              const {action} = current;
              if (await submit(action,{owner,currency:row.currency},`${subject} 的 ${row.currency} 钱包已执行${walletChanges[action][0]}`)) setCurrent(null);
            }}/>}
        </li>)}
      </ul>
    </div>}
  </section>;
}
