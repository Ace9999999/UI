import { useId, useRef, useState } from "react";
import Button from "../../components/button";
import { OrderTag, currencies, marketNames } from "./views";
import styles from "./operations.module.css";

export const delegatedTradeErrors = {
  delegated_trade_required: "此账号没有代客下单权限",
  suboperator_permission_required: "此运营子账户缺少所需权限",
  session_expired: "登录已过期，请重新登录",
  customer_disabled: "此客户已停用",
  invalid_order: "该市场找不到此股票代码",
  order_conflict: "此订单编号已被使用",
  already_done: "订单已结束，请刷新后查看",
  quote_unavailable: "当前没有可执行的报价",
  insufficient_cash: "客户在该市场的可用余额不足",
  insufficient_shares: "客户的可卖股数不足，请核对挂单与锁定持仓",
};

export function CancelDelegatedTrade({owner, order, request, onCancelled, busy}) {
  const [open,setOpen] = useState(false);
  const [cancelling,setCancelling] = useState(false);
  const [error,setError] = useState("");
  const active = useRef(false);
  if (!order.delegated || order.archived || !["pending","partial"].includes(order.status)) return null;

  async function submit(event) {
    event.preventDefault();
    if (active.current || busy) return;
    const reason = new FormData(event.currentTarget).get("reason").trim();
    if (!reason) {
      setError("请填写撤单原因");
      return;
    }
    setError("");
    active.current = true;
    setCancelling(true);
    try {
      const result = await request(`/customers/${owner}/delegated-orders/${order.id}/cancel`,{reason});
      setOpen(false);
      await onCancelled(result);
    } catch (failure) {
      setError(delegatedTradeErrors[failure.message] || failure.message || "撤单未完成");
    } finally {
      active.current = false;
      setCancelling(false);
    }
  }

  return <div className={styles.stack}>
    <div className={styles.actions}><Button aria-expanded={open} disabled={busy || cancelling}
      onClick={()=>setOpen(!open)}>代客撤单</Button></div>
    {open && <form className={styles.panel} aria-label="代客撤单确认" onSubmit={submit}>
      <label>撤单原因<input name="reason" required maxLength={200} disabled={busy || cancelling}/></label>
      <div className={styles.actions}><Button type="submit" variant="sell" disabled={busy || cancelling}>确认代客撤单</Button></div>
    </form>}
    {error && <p role="alert" className={styles.hint}>{error}</p>}
  </div>;
}

function priceInCents(text) {
  const parts = text.match(/^([0-9]{1,7})(?:[.,]([0-9]{1,2}))?$/);
  if (!parts) return null;
  const cents = Number(parts[1]) * 100 + Number((parts[2] || "").padEnd(2, "0"));
  return cents > 0 && cents <= 100_000_000 ? cents : null;
}

export default function DelegatedTrade({owner, request, onChanged, busy}) {
  const id = useId();
  const [open,setOpen] = useState(false);
  const [market,setMarket] = useState("US");
  const [kind,setKind] = useState("market");
  const [placing,setPlacing] = useState(false);
  const [error,setError] = useState("");
  const [order,setOrder] = useState(null);
  const active = useRef(false);
  const draft = useRef(null);
  const disabled = busy || placing;

  async function submit(event) {
    event.preventDefault();
    if (active.current || busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const reason = fields.get("reason").trim();
    const symbol = fields.get("symbol").trim().toUpperCase();
    const quantity = Number(fields.get("quantity"));
    const limitPrice = kind === "limit" ? priceInCents(fields.get("limit_price").trim()) : null;
    setError("");
    if (!reason || !/^[A-Z0-9]{1,12}$/.test(symbol) || !Number.isInteger(quantity) || quantity < 1 || quantity > 10_000) {
      setError("请填写正确的股票代码、股数和操作原因");
      return;
    }
    if (kind === "limit" && limitPrice === null) {
      setError("请填写有效限价，最多保留两位小数");
      return;
    }
    const body = {route:"local",market,symbol,side:fields.get("side"),kind,quantity,limit_price:limitPrice,reason};
    const fingerprint = JSON.stringify([owner, body]);
    if (draft.current?.fingerprint !== fingerprint) {
      draft.current = {fingerprint,id:crypto.randomUUID()};
    }
    active.current = true;
    setPlacing(true);
    try {
      const placed = await request(`/customers/${owner}/delegated-orders`, {...body,id:draft.current.id});
      draft.current = null;
      if (!form.isConnected) return;
      setOrder(placed);
      setOpen(false);
      setKind("market");
      setMarket("US");
      try {
        await onChanged();
      } catch {
        setError("订单已提交，客户资料暂未刷新");
      }
    } catch (failure) {
      setError(delegatedTradeErrors[failure.message] || failure.message || "下单未完成");
    } finally {
      active.current = false;
      setPlacing(false);
    }
  }

  return <div className={styles.stack}>
    <div className={styles.actions}>
      <Button variant="primary" disabled={disabled} aria-expanded={open} onClick={()=>setOpen(!open)}>代客下单</Button>
    </div>
    {order && <>
      <div className={styles.actions} role="status" aria-live="polite">
        <span>{order.status === "cancelled" ? "订单已撤销" : "订单已提交"} · {order.symbol} · {order.quantity} 股</span>
        <OrderTag status={order.status}/>
      </div>
      <CancelDelegatedTrade owner={owner} order={order} request={request} busy={disabled}
        onCancelled={async result=>{setOrder(result);await onChanged();}}/>
    </>}
    {error && <p role="alert" className={styles.hint}>{error}</p>}
    {open && <form className={styles.panel} aria-label="代客股票下单" onSubmit={submit}>
      <div className={styles.actions}>
        <label><span id={`${id}-market`}>市场</span><select name="market" aria-labelledby={`${id}-market`}
          value={market} disabled={disabled} onChange={event=>setMarket(event.target.value)}>
          {Object.entries(marketNames).map(([code,name])=><option value={code} key={code}>{name} · {code}</option>)}
        </select></label>
        <label>股票代码<input name="symbol" required maxLength={12} autoCapitalize="characters" disabled={disabled}/></label>
        <label><span id={`${id}-side`}>方向</span><select name="side" aria-labelledby={`${id}-side`} disabled={disabled}>
          <option value="buy">买入</option><option value="sell">卖出</option>
        </select></label>
        <label>股数<input name="quantity" type="number" inputMode="numeric" min={1} max={10000} step={1} required disabled={disabled}/></label>
      </div>
      <div className={styles.actions}>
        <label><span id={`${id}-kind`}>订单类型</span><select name="kind" aria-labelledby={`${id}-kind`}
          value={kind} disabled={disabled} onChange={event=>setKind(event.target.value)}>
          <option value="market">市价</option><option value="limit">限价</option>
        </select></label>
        {kind === "limit" && <label>限价（{currencies[market]}）<input name="limit_price" inputMode="decimal" required disabled={disabled}/></label>}
      </div>
      <label>操作原因<input name="reason" required maxLength={200} disabled={disabled}/></label>
      <div className={styles.actions}>
        <Button type="submit" variant="primary" disabled={disabled}>{placing ? "正在提交…" : "确认代客下单"}</Button>
        <Button disabled={disabled} onClick={()=>setOpen(false)}>关闭</Button>
      </div>
    </form>}
  </div>;
}
