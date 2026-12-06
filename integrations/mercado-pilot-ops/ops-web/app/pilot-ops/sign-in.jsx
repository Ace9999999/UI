import {useState} from "react";
import {LoginField, LoginLayout} from "../../mobile/src/LoginLayout";
import "../../mobile/src/inter.css";

export default function OperationsSignIn({submit, busy, message, totpStep}) {
  const [visible,setVisible] = useState(false);
  return <LoginLayout locale="zh-CN"
    title="运营后台登录" heroLabel="管理端" heroTitle="运营后台"
    features={["客户与账户管理","订单查询与成交记录","业务审核与资金明细"]}
    note="请使用获授权的运营账号。">
    <form onSubmit={submit}>
      <LoginField id="ops-login" label="邮箱或手机号">
        <input id="ops-login" name="login" autoComplete="username" autoCapitalize="none" spellCheck={false} required/>
      </LoginField>
      <LoginField id="ops-password" label="密码">
        <input id="ops-password" name="password" type={visible?"text":"password"} autoComplete="current-password" required/>
        <button type="button" aria-controls="ops-password" disabled={busy} onClick={()=>setVisible(value=>!value)}>
          {visible?"隐藏":"显示"}
        </button>
      </LoginField>
      {totpStep && <LoginField id="ops-totp" label="动态验证码">
        <input id="ops-totp" name="totp_code" type="text" inputMode="numeric" autoComplete="one-time-code"
          pattern="[0-9]{6}" maxLength={6} autoFocus required/>
      </LoginField>}
      {message && <p className="trade-signin__error" role="status">{message}</p>}
      <button className="trade-signin__submit" type="submit" disabled={busy}>登录</button>
    </form>
  </LoginLayout>;
}
