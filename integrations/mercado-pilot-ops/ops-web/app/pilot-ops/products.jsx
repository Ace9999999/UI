import pilot from "../pilot-admin/pilot.module.css";
import styles from "./operations.module.css";

const states = {pending:"待处理", confirmed:"已确认", cancelled:"已撤销", reset:"已重置", filled:"已成交",
  expired:"已到期", settled:"已配售"};
const transfers = {add:"划入", remove:"收回", reset:"重置"};

function Records({title, rows, render}) {
  return <div className={styles.record}><h3>{title} · {rows.length}</h3>
    {rows.length ? <ul className={styles.rows}>{rows.map((row,index)=><li key={row.id || index}>{render(row)}</li>)}</ul> : <p>暂无记录</p>}
  </div>;
}

// Read-only on purpose: the console offers no way to change a customer's product results.
export default function ProductRecords({products, money, date}) {
  return <section className={pilot.card}><h2>产品记录（只读）</h2>
    <div className={styles.records}>
      <div className={styles.record}><h3>量化账户</h3>
        <ul className={styles.rows}>{products.quant.wallets.map(row=><li key={row.currency}>
          <span>{row.currency} · 已分配 {money(row.allocated,row.currency)}</span></li>)}
          {products.quant.history.map(row=><li key={row.id}><span>{transfers[row.action] || row.action} {money(row.amount,row.currency)}</span>
            <small>{date(row.created)}</small></li>)}</ul>
      </div>
      <Records title="基金申购" rows={products.funds} render={row=><>
        <span>{money(row.amount,row.currency)} · {states[row.status] || row.status}</span>
        {row.status==="confirmed" && row.remaining_units != null && <small>剩余 {(row.remaining_units/10000).toLocaleString("zh-CN")} 份</small>}
        <small>{date(row.created)}</small></>}/>
      <Records title="大宗交易" rows={products.blocks} render={row=><>
        <span>{row.symbol} · {row.quantity} 股 × {money(row.price,row.currency)} · {states[row.status] || row.status}</span>
        <small>{date(row.created)}</small></>}/>
      <Records title="IPO 申购" rows={products.ipo} render={row=><>
        <span>{row.title} · 申购 {row.quantity} 股 · 获配 {row.allocated} 股 · {states[row.status] || row.status}</span>
        <small>{money(row.requested_amount,row.currency)} · {date(row.created)}</small></>}/>
    </div>
  </section>;
}
