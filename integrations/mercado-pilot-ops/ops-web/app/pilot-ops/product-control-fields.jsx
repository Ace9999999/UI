import { useId, useState } from "react";
import Button from "../../components/button";
import { currencies, marketNames } from "./views";
import styles from "./operations.module.css";

export const PAGE_SIZE = 6;

export function PageButtons({page,next,change,label,disabled=false}) {
  if (!page && !next) return null;
  return <nav className={styles.actions} aria-label={label}>
    <Button disabled={disabled || !page} onClick={()=>change(page-1)}>上一页</Button>
    <span>第 {page+1} 页</span>
    <Button disabled={disabled || !next} onClick={()=>change(page+1)}>下一页</Button>
  </nav>;
}

export function MarketField({defaultValue, disabled}) {
  const label = useId();
  return <label><span id={label}>市场</span><select aria-labelledby={label} name="market" defaultValue={defaultValue} disabled={disabled}>
    {Object.entries(marketNames).map(([code,name])=><option value={code} key={code}>{name} · {code}</option>)}
  </select></label>;
}

export function CurrencyField({defaultValue, disabled}) {
  const label = useId();
  return <label><span id={label}>币种</span><select aria-labelledby={label} name="currency" defaultValue={defaultValue} disabled={disabled}>
    {Object.values(currencies).map(currency=><option key={currency}>{currency}</option>)}
  </select></label>;
}

export function CustomerPicker({customers, selected=[], toggle, disabled}) {
  const [query,setQuery] = useState("");
  const [page,setPage] = useState(0);
  const term = query.trim().toLowerCase();
  const found = customers.filter(customer=>customer.login.toLowerCase().includes(term) || String(customer.id) === term);
  return <div className={styles.stack}>
    <label>搜索客户邮箱或编号<input type="search" value={query} disabled={disabled}
      onChange={event=>{setQuery(event.target.value);setPage(0);}}/></label>
    {found.length === 0 && <p className={styles.empty}>没有符合条件的客户</p>}
    <div className={styles.actions}>
      {found.slice(page*PAGE_SIZE,(page+1)*PAGE_SIZE).map(customer=>{
        const checked = selected.includes(customer.id);
        return <Button key={customer.id} variant={checked ? "primary" : "neutral"} className={styles.wrapButton}
          aria-pressed={checked} disabled={disabled} onClick={()=>toggle(customer.id)}>{customer.login} · #{customer.id}</Button>;
      })}
    </div>
    <PageButtons page={page} next={(page+1)*PAGE_SIZE < found.length} change={setPage} disabled={disabled} label="客户搜索分页"/>
  </div>;
}

export function Confirmation({title, context, label, busy, submit, cancel, children, danger=false}) {
  return <form className={styles.panel} aria-label={title} onSubmit={event=>{
    event.preventDefault();
    submit(new FormData(event.currentTarget));
  }}>
    <h3>{title}</h3>
    {context && <p className={styles.hint}>{context}</p>}
    {children}
    <div className={styles.actions}>
      <Button type="submit" variant={danger ? "sell" : "primary"} disabled={busy}>{label}</Button>
      <Button disabled={busy} onClick={cancel}>取消</Button>
    </div>
  </form>;
}
