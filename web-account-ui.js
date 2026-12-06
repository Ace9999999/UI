(()=>{
  if(window.__webAccountUiV1) return;
  const rail=document.querySelector('.rail'); if(!rail) return;
  window.__webAccountUiV1=true;
  const style=document.createElement('style');
  style.textContent=`
    #web-acct-open{margin-top:5px!important}
    #web-acct-overlay{position:fixed;inset:0;z-index:99999;display:none;align-items:center;justify-content:center;padding:28px;background:rgba(2,4,8,.72);backdrop-filter:blur(8px);font-family:Inter,system-ui,sans-serif;color:#e9ecf2}
    #web-acct-overlay.on{display:flex}
    #web-acct-dialog{width:min(1120px,96vw);max-height:min(900px,92vh);overflow:auto;border:1px solid rgba(255,255,255,.11);border-radius:20px;background:#0d1015;box-shadow:0 30px 100px rgba(0,0,0,.65)}
    .wa-head{position:sticky;top:0;z-index:2;display:flex;justify-content:space-between;align-items:center;padding:20px 24px;background:rgba(13,16,21,.94);border-bottom:1px solid rgba(255,255,255,.08);backdrop-filter:blur(14px)}
    .wa-head h2{margin:0;font-size:20px;font-weight:500}.wa-head p{margin:5px 0 0;color:#939ba9;font-size:12px}
    .wa-close{width:36px;height:36px;border-radius:10px;border:1px solid rgba(255,255,255,.1);background:#151920;color:#dce2ec;font-size:20px;cursor:pointer}
    .wa-content{padding:20px 24px 26px;display:grid;grid-template-columns:minmax(0,1.65fr) minmax(280px,.85fr);gap:16px}
    .wa-stack{display:grid;gap:14px;align-content:start}.wa-card{padding:17px;border:1px solid rgba(255,255,255,.08);border-radius:15px;background:#11151b}
    .wa-title{display:flex;justify-content:space-between;align-items:center;gap:14px;margin-bottom:14px;font-size:14px;color:#e9ecf2}
    .wa-muted{color:#939ba9;font-size:11px}.wa-total{font-size:29px;letter-spacing:-.4px;margin-top:8px}.wa-brand{display:flex;align-items:center;gap:10px}
    .wa-avatar{width:42px;height:42px;border-radius:50%;display:grid;place-items:center;background:linear-gradient(135deg,#8aa4c8,#e6c9a8);color:#111;font-size:17px}
    .wa-pill{border:1px solid rgba(61,220,151,.25);color:#3ddc97;background:rgba(61,220,151,.08);border-radius:99px;padding:5px 9px;font-size:10px}
    .wa-coins{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.wa-coin{padding:14px;border:1px solid rgba(255,255,255,.07);border-radius:12px;background:#0d1117}
    .wa-coin-top{display:flex;justify-content:space-between;font-size:13px}.wa-coin strong{font-weight:500}.wa-coin-total{margin:12px 0;font-size:18px}.wa-pairs{display:grid;gap:7px;color:#a8afbb;font-size:10px}.wa-pairs span{display:flex;justify-content:space-between;gap:8px}
    .wa-actions{display:flex;gap:8px;flex-wrap:wrap}.wa-btn{border:1px solid rgba(255,255,255,.1);border-radius:10px;background:#171c24;color:#e5e9f0;padding:9px 12px;font-size:11px;cursor:pointer}.wa-btn.primary{background:#1760c4;border-color:#2876d7}
    .wa-row{display:flex;justify-content:space-between;gap:12px;padding:10px 0;border-bottom:1px solid rgba(255,255,255,.07);font-size:11px}.wa-row:last-child{border:0}.wa-row small{color:#9299a4}.wa-row b{font-weight:500}
    .wa-table{width:100%;border-collapse:collapse;font-size:10px}.wa-table th,.wa-table td{text-align:left;padding:9px 7px;border-bottom:1px solid rgba(255,255,255,.06)}.wa-table th{color:#858d9a;font-weight:400}.wa-table td:last-child{text-align:right}
    .wa-note{font-size:10px;line-height:1.55;color:#9ba4b2;padding:11px 12px;background:rgba(60,155,255,.07);border-radius:10px}
    #web-acct-toast{position:fixed;z-index:100000;left:50%;bottom:28px;transform:translateX(-50%);display:none;padding:11px 16px;border:1px solid rgba(255,255,255,.15);border-radius:12px;background:#1a2029;color:#e9ecf2;font-size:12px}
    #web-acct-toast.on{display:block}
    @media(max-width:900px){.wa-content{grid-template-columns:1fr}.wa-coins{grid-template-columns:1fr}.wa-head{padding:16px}.wa-content{padding:14px}.wa-total{font-size:25px}#web-acct-overlay{padding:10px}#web-acct-dialog{max-height:96vh}}
  `;
  document.head.appendChild(style);
  const accountButton=document.createElement('button');
  accountButton.className='rl';accountButton.id='web-acct-open';accountButton.setAttribute('aria-label','账户中心');
  accountButton.innerHTML='<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="3.5"/><path d="M5 20c.8-3.4 3.1-5 7-5s6.2 1.6 7 5"/></svg><span>账户</span>';
  const spacer=[...rail.children].find(x=>x.tagName==='DIV'&&x.style.flex==='1');
  rail.insertBefore(accountButton,spacer||null);
  const overlay=document.createElement('div');overlay.id='web-acct-overlay';overlay.setAttribute('role','dialog');overlay.setAttribute('aria-modal','true');overlay.setAttribute('aria-label','账户中心');
  overlay.innerHTML=`<section id="web-acct-dialog"><header class="wa-head"><div><h2>账户中心</h2><p>用户资料 · MXN / USD / USDT · 资金流水</p></div><button class="wa-close" data-close aria-label="关闭">×</button></header><div class="wa-content"><div class="wa-stack"><section class="wa-card"><div class="wa-title"><div class="wa-brand"><span class="wa-avatar">L</span><div>Lin Wei<div class="wa-muted" style="margin-top:4px">账户 ID 8820 3315 · lin.wei@mail.com</div></div></div><span class="wa-pill">ACTIVE · KYC 已通过</span></div><div class="wa-muted">账户总资产（分币种核算）</div><div class="wa-total">MXN 167,420.00</div><div class="wa-muted" style="margin-top:5px">USD 20,500.00　·　USDT 8,500.00</div></section><section class="wa-card"><div class="wa-title"><span>多币种账户</span><span class="wa-muted">余额 · 占用 · 收益</span></div><div class="wa-coins"><article class="wa-coin"><div class="wa-coin-top"><strong>MXN</strong><span class="wa-muted">墨西哥比索</span></div><div class="wa-coin-total">167,420.00</div><div class="wa-pairs"><span>可用 <b>147,000.00</b></span><span>冻结 <b>12,000.00</b></span><span>订单占用 <b>8,420.00</b></span><span>累计 / 浮动收益 <b>4,280.50 / 351.20</b></span></div></article><article class="wa-coin"><div class="wa-coin-top"><strong>USD</strong><span class="wa-muted">美元</span></div><div class="wa-coin-total">20,500.00</div><div class="wa-pairs"><span>可用 <b>18,420.55</b></span><span>冻结 <b>1,250.00</b></span><span>订单占用 <b>829.45</b></span><span>累计 / 浮动收益 <b>812.40 / 124.85</b></span></div></article><article class="wa-coin"><div class="wa-coin-top"><strong>USDT</strong><span class="wa-muted">Tether USD</span></div><div class="wa-coin-total">8,500.00</div><div class="wa-pairs"><span>可用 <b>7,800.00</b></span><span>冻结 <b>500.00</b></span><span>订单占用 <b>200.00</b></span><span>累计 / 浮动收益 <b>92.10 / 18.00</b></span></div></article></div></section><section class="wa-card"><div class="wa-title"><span>最近资金流水</span><button class="wa-btn" data-action="ledger">查看全部</button></div><table class="wa-table"><thead><tr><th>时间</th><th>类型 / 说明</th><th>金额</th><th>币种</th></tr></thead><tbody><tr><td>14:28</td><td>账户划转</td><td>+250.00</td><td>USDT</td></tr><tr><td>12:16</td><td>订单占用</td><td>−8,420.00</td><td>MXN</td></tr><tr><td>09:21</td><td>链上入账</td><td>+1,000.00</td><td>USDT</td></tr></tbody></table></section></div><aside class="wa-stack"><section class="wa-card"><div class="wa-title"><span>账户收益</span><span class="wa-muted">以币种分别记账</span></div><div class="wa-row"><span>USD 累计收益</span><b>+812.40</b></div><div class="wa-row"><span>USD 浮动收益</span><b>+124.85</b></div><div class="wa-row"><span>MXN 累计收益</span><b>+4,280.50</b></div><div class="wa-row"><span>USDT 累计收益</span><b>+92.10</b></div></section><section class="wa-card"><div class="wa-title"><span>账户安全</span><span class="wa-pill">安全</span></div><div class="wa-row"><span>实名认证</span><b>KYC_APPROVED</b></div><div class="wa-row"><span>令牌会话</span><b>有效 · 将自动刷新</b></div><div class="wa-row"><span>VIP 等级</span><b>VIP 2 · 尊享</b></div><div class="wa-row"><span>划转 / 资金操作</span><b>需服务端校验</b></div></section><section class="wa-card"><div class="wa-title">快捷操作</div><div class="wa-actions"><button class="wa-btn primary" data-action="transfer">账户划转</button><button class="wa-btn" data-action="freeze">冻结资金</button><button class="wa-btn" data-action="unfreeze">解冻资金</button><button class="wa-btn" data-action="password">修改密码</button><button class="wa-btn" data-action="logout">退出登录</button></div></section><div class="wa-note">余额不得由界面直接修改。增加、扣减、冻结、解冻与划转均需创建资金流水，由账务服务校验并记账。展示金额为原型示例。</div></aside></div></section>`;
  document.body.appendChild(overlay);
  const toast=document.createElement('div');toast.id='web-acct-toast';toast.setAttribute('role','status');document.body.appendChild(toast);
  const notify=msg=>{toast.textContent=msg;toast.classList.add('on');setTimeout(()=>toast.classList.remove('on'),2200)};
  accountButton.addEventListener('click',()=>overlay.classList.add('on'));
  overlay.addEventListener('click',e=>{
    if(e.target===overlay||e.target.closest('[data-close]')){overlay.classList.remove('on');return;}
    const a=e.target.closest('[data-action]')?.dataset.action;if(!a)return;
    const messages={ledger:'资金流水为只增不改记录，已打开完整流水视图（演示）',transfer:'划转请求已创建示例；正式流程先生成资金流水，不直接修改余额',freeze:'冻结申请已创建示例；正式流程将校验并登记资金流水',unfreeze:'解冻申请已创建示例；正式流程将校验并登记资金流水',password:'请在登录安全页完成密码修改与身份校验',logout:'已安全退出登录（演示）；实际会撤销会话并清除令牌'};
    notify(messages[a]||'操作已提交（演示）');
    if(a==='logout')overlay.classList.remove('on');
  });
  document.addEventListener('keydown',e=>{if(e.key==='Escape')overlay.classList.remove('on')});
})();
