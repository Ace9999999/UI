"use client";

import {useEffect, useRef} from "react";
import Button from "../../components/button";
import styles from "./operations.module.css";

export default function CustomerMirror({grant, close}) {
  const dialog = useRef(null);
  const frame = useRef(null);

  function authenticate() {
    frame.current?.contentWindow?.postMessage({type:"pilot-mirror-auth",token:grant.token},window.location.origin);
  }

  useEffect(()=>{
    const element = dialog.current;
    const focused = document.activeElement;
    element.showModal();
    function receive(event) {
      if (event.origin!==window.location.origin || event.source!==frame.current?.contentWindow) return;
      if (event.data?.type==="pilot-mirror-ready") authenticate();
      if (event.data?.type==="pilot-mirror-close") close();
    }
    window.addEventListener("message", receive);
    return ()=>{
      window.removeEventListener("message", receive);
      element.close();
      focused?.focus();
    };
    // The keyed dialog always belongs to a single immutable grant.
  },[grant.id]);

  return <dialog ref={dialog} className={styles.mirrorDialog} aria-labelledby="mirror-title"
    onCancel={event=>{event.preventDefault();close();}}>
    <header>
      <div><h2 id="mirror-title">App 镜像</h2><p>{grant.login} · {grant.canTrade?"可代客操作":"交易只读"}</p></div>
      <Button onClick={close}>退出镜像</Button>
    </header>
    <iframe ref={frame} onLoad={authenticate} title="客户手机端镜像"
      src="/pilot-ops/mirror/index.html" referrerPolicy="no-referrer"/>
    <aside className={styles.mirrorContext} aria-label="镜像会话信息">
      <section className={styles.card}><h2>客户信息</h2>
        <dl className={styles.facts}><dt>客户账号</dt><dd>{grant.login}</dd>
          <dt>客户编号</dt><dd>{grant.owner}</dd>
          <dt>VIP 等级</dt><dd>{grant.vipLevel>0?`VIP ${grant.vipLevel}`:"普通"}</dd>
          <dt>交易权限</dt><dd>{grant.canTrade?"可代客操作":"仅查看交易"}</dd>
          <dt>会话有效期至</dt><dd>{new Date(grant.expires*1000).toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"})}</dd>
        </dl>
      </section>
      <section className={styles.card}><h2>操作留痕</h2>
        <p className={styles.hint}>通过镜像提交的操作会记录当前运营账号。</p>
      </section>
    </aside>
  </dialog>;
}
