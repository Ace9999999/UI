import {useEffect, useState} from "react";
import Button from "../../components/button";
import styles from "./operations.module.css";
import {date} from "./views";

export const totpErrors = {
  totp_required:"请输入验证器中的六位动态验证码",
  invalid_totp:"验证码错误、已过期或已使用，请输入新的验证码",
  totp_unavailable:"验证器服务暂不可用",
  totp_already_enabled:"此账号已启用动态验证码",
  totp_setup_required:"设置已失效，请重新生成绑定密钥",
  totp_not_enabled:"此账号尚未启用动态验证码",
};

export default function TotpSettings({request, onSessionExpired}) {
  const [status,setStatus] = useState(null);
  const [setup,setSetup] = useState(null);
  const [working,setWorking] = useState(false);
  const [error,setError] = useState("");

  useEffect(()=>{
    let current = true;
    request("/totp").then(value=>{if(current) setStatus(value)}).catch(failure=>{
      if (!current) return;
      if (failure.message==="session_expired") onSessionExpired();
      else setError(totpErrors[failure.message] || failure.message);
    });
    return ()=>{current=false;};
  },[request,onSessionExpired]);

  async function submit(event, action) {
    event.preventDefault();
    if (working) return;
    const body = Object.fromEntries(new FormData(event.currentTarget));
    setWorking(true);
    setError("");
    try {
      const result = await request("/totp"+action,body);
      if (action==="") setSetup(result);
      else {
        setSetup(null);
        setStatus(result);
      }
    } catch (failure) {
      if (failure.message==="session_expired") onSessionExpired();
      else setError(totpErrors[failure.message] || failure.message);
    } finally {
      setWorking(false);
    }
  }

  const password = <label>当前密码<input name="password" type="password" autoComplete="current-password" required disabled={working}/></label>;
  const code = <label>动态验证码<input name="totp_code" type="text" inputMode="numeric" autoComplete="one-time-code"
    pattern="[0-9]{6}" maxLength={6} required disabled={working}/></label>;

  return <section className={styles.card}>
    <h2>动态验证码设置</h2>
    {error && <p role="alert" className={styles.notice}>{error}</p>}
    {!status && !error && <p role="status">正在读取状态…</p>}
    {status && <p role="status">{status.enabled ? "动态验证码已启用" : "动态验证码未启用"}</p>}
    {status && !status.available && <p role="alert">验证器服务暂不可用。</p>}
    {status?.available && (status.enabled
      ? <form className={styles.panel} aria-label="停用动态验证码" onSubmit={event=>submit(event,"/disable")}>
        {password}{code}<Button type="submit" variant="sell" disabled={working}>停用动态验证码</Button>
      </form>
      : setup ? <form className={styles.panel} aria-label="确认绑定" onSubmit={event=>submit(event,"/confirm")}>
        <p>在验证器中手动添加账户，类型选基于时间，在 {date(setup.expires_at)} 前输入生成的六位验证码。</p>
        <label>绑定密钥<input value={setup.secret} readOnly autoComplete="off" spellCheck={false} onFocus={event=>event.currentTarget.select()}/></label>
        {code}
        <div className={styles.actions}>
          <Button type="submit" variant="primary" disabled={working}>确认绑定</Button>
          <Button disabled={working} onClick={()=>setSetup(null)}>重新生成</Button>
        </div>
      </form> : <form className={styles.panel} aria-label="设置动态验证码" onSubmit={event=>submit(event,"")}>
        {password}<Button type="submit" variant="primary" disabled={working}>生成绑定密钥</Button>
      </form>)}
  </section>;
}
