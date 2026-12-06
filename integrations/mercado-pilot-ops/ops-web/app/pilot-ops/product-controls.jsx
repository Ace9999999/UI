import { useEffect, useRef, useState } from "react";
import Button from "../../components/button";
import { Applications, ManagedOffers } from "./product-offer-forms";
import { StockControls, WalletControls } from "./product-stock-wallet";
import styles from "./operations.module.css";

const controls = [
  ["stock","股票目录"], ["merchant-stock","商家股票"], ["quant","量化钱包"], ["fund","基金"], ["block","大宗交易"], ["ipo","IPO"], ["applications","申请审核"],
];

export const productControlErrors = {
  invalid_product_action:"此产品不支持该操作",
  invalid_product_control:"请核对产品资料",
  invalid_request:"请核对表单内容",
  invalid_stock_control:"请核对股票市场及代码",
  unknown_stock:"此标的不在当前行情池",
  stock_delisted:"此标的已下架，请先重新上架",
  stock_already_exists:"该市场已存在相同股票代码",
  stock_demo_only:"新增标的仅可发布到平台参考报价列表",
  invalid_wallet_control:"请核对客户及钱包币种",
  customer_not_found:"未找到此试用客户",
  quant_wallet_funded:"钱包仍有余额，客户须先全部划回主钱包",
  invalid_offer:"请核对产品名称、标的、金额、配额和开放时间",
  invalid_offer_review:"请核对审核资料",
  invalid_offer_allocation:"请核对配售股数",
  invalid_offer_customer:"部分适用客户已不存在，请重新选择",
  offer_id_in_use:"此产品编号已被占用",
  offer_not_found:"找不到此产品",
  offer_withdrawn:"产品已撤回",
  offer_capacity_committed:"新配额低于已占用配额",
  offer_terms_committed:"产品已有申请，币种、标的、价格和每手股数等条款已锁定",
  invalid_offer_status:"产品状态已变化，请刷新后核对",
  offer_window_closed:"开放窗口已结束，请先调整截止时间",
  offer_application_not_found:"找不到此申请",
  offer_application_closed:"此申请已处理或撤销，请刷新后核对",
  ipo_allocation_not_open:"尚未到最早配售时间",
  ipo_stock_unavailable:"请填写该币种市场内可交易的股票代码",
  offer_capacity_exceeded:"配售股数超过申购股数或剩余配额",
};

export default function ProductControls({primary, customers, initialOwner, request, onSessionExpired}) {
  const [kind,setKind] = useState(initialOwner == null ? "stock" : "quant");
  const [owner,setOwner] = useState(initialOwner);
  const [offset,setOffset] = useState(0);
  const [revision,setRevision] = useState(0);
  const [record,setRecord] = useState(null);
  const [pending,setPending] = useState(false);
  const [mutation,setMutation] = useState(null);
  const writing = useRef(false);
  const merchantStocks = kind === "merchant-stock";
  const path = `/product-controls/${merchantStocks ? "stock" : kind}`;
  const params = new URLSearchParams();
  if (kind === "quant" && owner != null) params.set("owner",owner);
  if (offset) params.set("offset",offset);
  const lookup = kind === "quant" && owner == null ? null : path + (params.size ? `?${params}` : "");
  const requestKey = lookup && `${lookup}#${kind}:${revision}`;
  const previous = record?.lookup === lookup ? record : null;
  const result = previous?.key === requestKey ? previous : null;
  const items = previous?.items;
  const loading = Boolean(lookup && !result);

  useEffect(()=>{
    if (!lookup) return;
    let active = true;
    request(lookup).then(data=>{
      if (active) setRecord({key:requestKey, lookup, items:data.items});
    }).catch(error=>{
      if (!active) return;
      if (error.message === "session_expired") onSessionExpired();
      setRecord(previous=>({
        key:requestKey, lookup, items:previous?.lookup === lookup ? previous.items : undefined, error:error.message,
      }));
    });
    return ()=>{active=false;};
  },[lookup,requestKey,request,onSessionExpired]);

  function refresh() {
    setRevision(value=>value+1);
  }

  function pickKind(next) {
    if (kind === next) return;
    setMutation(null);
    setOffset(0);
    setRecord(null);
    setKind(next);
  }

  function pickOwner(next) {
    if (owner === next) return;
    setMutation(null);
    setRecord(null);
    setOwner(next);
  }

  function pickPage(next) {
    setMutation(null);
    setRecord(null);
    setOffset(next);
  }

  async function submit(action, data, success) {
    if (writing.current || loading || result?.error) return false;
    writing.current = true;
    setPending(true);
    setMutation(null);
    try {
      await request(path,{action,...data});
      setMutation({text:success});
      refresh();
      return true;
    } catch (error) {
      if (error.message === "session_expired") onSessionExpired();
      setMutation({error:true,text:error.message});
      refresh();
      return false;
    } finally {
      writing.current = false;
      setPending(false);
    }
  }

  const busy = pending || loading || Boolean(result?.error);
  const editor = {items, busy, submit};
  return <div className={styles.stack}>
    <div className={styles.cardHead}>
      <nav className={styles.controlTabs} aria-label="产品管理导航">
        {controls.filter(([id])=>id!=="applications" || primary).map(([id,label])=><button type="button" key={id} disabled={pending}
          aria-pressed={kind===id} onClick={()=>pickKind(id)}>{label}</button>)}
      </nav>
      <Button disabled={pending || loading || !lookup} onClick={refresh}>刷新当前列表</Button>
    </div>
    {mutation && <p className={styles.notice} role={mutation.error ? "alert" : "status"}>{mutation.text}</p>}
    {result?.error && <p className={styles.notice} role="alert">列表读取失败。{result.error}</p>}
    {loading && <p className={styles.hint} role="status">读取列表中…</p>}
    {(kind==="stock" || merchantStocks) && <StockControls key={kind} {...editor} merchantOnly={merchantStocks}/>}
    {kind==="quant" && <WalletControls {...editor} customers={customers} owner={owner}
      pickOwner={pickOwner} pending={pending}/>}
    {kind==="applications" && <Applications {...editor} customers={customers} offset={offset} pickPage={pickPage}/>}
    {["fund","block","ipo"].includes(kind) && <ManagedOffers key={kind} kind={kind}
      customers={customers} offset={offset} pickPage={pickPage} {...editor}/>}
  </div>;
}
