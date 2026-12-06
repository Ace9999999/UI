import { useState } from "react";
import Button from "../../components/button";
import pilot from "../pilot-admin/pilot.module.css";
import styles from "./operations.module.css";

const languages = [["es","西班牙语"],["ro","罗马尼亚语"],["zh","中文"]];
const kinds = {news:"新闻", guide:"指南"};
const marketNames = {MX:"墨西哥", RO:"罗马尼亚", US:"美国"};
const blank = () => ({kind:"news", market:"MX", date:new Date().toISOString().slice(0,10), source:"", url:"",
  es:{title:"",body:""}, ro:{title:"",body:""}, zh:{title:"",body:""}});
const toForm = item => ({kind:item.kind, market:item.market || "", date:item.date, source:item.source, url:item.url,
  ...Object.fromEntries(languages.map(([key])=>[key,{title:item[key][0], body:item[key][1]}]))});

export default function Content({items, admin, busy, save, move}) {
  const [editing,setEditing] = useState(null);
  const [form,setForm] = useState(blank);
  const set = (key,value) => setForm(current=>({...current,[key]:value}));
  const text = (language,key,value) => setForm(current=>({...current,[language]:{...current[language],[key]:value}}));

  function reset() { setEditing(null); setForm(blank()); }

  async function submit(event) {
    event.preventDefault();
    if (await save(editing,{...form, market:form.market || null})) reset();
  }

  return <section className={admin ? `${pilot.card} ${styles.editor}` : pilot.card}><h2>新闻与指南</h2>
    <p className={styles.hint}>先存草稿，点发布后客户才看得到。新闻必须写来源名称和 https 链接。</p>
    {admin && <form className={styles.article} onSubmit={submit}>
      <div className={styles.fields}>
        <label>类型<select value={form.kind} onChange={event=>set("kind",event.target.value)}>
          <option value="news">新闻</option><option value="guide">指南</option></select></label>
        <label>市场<select value={form.market} onChange={event=>set("market",event.target.value)}>
          <option value="">不限</option>{Object.entries(marketNames).map(([key,name])=><option key={key} value={key}>{name}</option>)}</select></label>
        <label>日期<input type="date" required value={form.date} onChange={event=>set("date",event.target.value)}/></label>
        <label>来源名称<input value={form.source} maxLength={120} required={form.kind==="news"} onChange={event=>set("source",event.target.value)}/></label>
        <label className={styles.wide}>来源链接<input type="url" value={form.url} maxLength={500} pattern="https://.*"
          required={form.kind==="news"} placeholder="https://" onChange={event=>set("url",event.target.value)}/></label>
      </div>
      {languages.map(([key,name])=><fieldset key={key}><legend>{name}</legend>
        <label>标题<input required maxLength={160} value={form[key].title} onChange={event=>text(key,"title",event.target.value)}/></label>
        <label>正文<textarea required maxLength={1500} rows={4} value={form[key].body} onChange={event=>text(key,"body",event.target.value)}/></label>
      </fieldset>)}
      <div className={styles.actions}>
        <Button type="submit" variant="primary" disabled={busy}>{editing ? "保存修改" : "存为草稿"}</Button>
        {editing && <Button onClick={reset}>放弃修改</Button>}
      </div>
    </form>}
    {items.length ? <ul className={styles.rows}>{items.map(item=><li key={item.id}>
      <span>{kinds[item.kind]} · {item.status==="published" ? "已发布" : "草稿"} · {item.zh[0]}</span>
      <small>{item.date} · {item.source || "无来源"} · 最后操作 {item.editor}</small>
      {admin && <div className={styles.actions}>
        <Button disabled={busy} onClick={()=>{setEditing(item.id);setForm(toForm(item));window.scrollTo({top:0});}}>编辑</Button>
        <Button disabled={busy} onClick={()=>move(item.id,item.status==="published" ? "withdraw" : "publish")}>
          {item.status==="published" ? "撤下" : "发布"}</Button>
      </div>}
    </li>)}</ul> : <p className={styles.empty}>还没有后台发布的内容</p>}
  </section>;
}
