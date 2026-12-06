/* Account and wallet prototype extension for the existing mobile trading client. */
(()=>{
  if (window.__accountUiV1) return;
  window.__accountUiV1 = true;
  const style = document.createElement('style');
  style.textContent = `
    .acct-hero{padding:18px 20px;border-radius:18px;background:linear-gradient(135deg,rgba(60,155,255,.18),rgba(212,177,106,.08));border:1px solid var(--c-cardline)}
    .acct-big{font-size:30px;letter-spacing:-.5px;color:var(--c-text);margin-top:8px}
    .acct-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;padding:12px 0}
    .acct-stat{padding:12px;border-radius:12px;background:var(--c-field);border:1px solid var(--c-cardline);min-width:0}
    .acct-stat .k{font-size:11px;line-height:1.35}.acct-stat .v{font-size:15px;margin-top:6px;white-space:nowrap}
    .acct-currency{padding:14px 16px;border-radius:14px;background:var(--c-card);border:1px solid var(--c-cardline);margin:10px 0}
    .acct-currency-head{display:flex;align-items:center;justify-content:space-between;gap:10px}
    .acct-coin{font-size:16px;color:var(--c-text)}.acct-code{font-size:11px;color:var(--c-muted);margin-left:7px}
    .acct-actions{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:14px}
    .acct-action{border:1px solid var(--c-cardline);border-radius:12px;background:var(--c-field);color:var(--c-text);padding:11px 6px;font-size:12px}
    .acct-action small{display:block;color:var(--c-muted);font-size:10px;margin-top:4px}
    .acct-row{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:12px 0;border-bottom:1px solid var(--c-line)}
    .acct-row:last-child{border-bottom:0}.acct-note{padding:12px 14px;border-radius:12px;background:rgba(60,155,255,.08);color:var(--c-muted);font-size:11px;line-height:1.55}
    .acct-state{display:inline-flex;align-items:center;gap:6px;border:1px solid rgba(61,220,151,.28);border-radius:99px;padding:5px 10px;color:#3ddc97;font-size:11px}
    .acct-state:before{content:'';width:6px;height:6px;border-radius:50%;background:currentColor}
    .acct-timeline{display:grid;gap:0}.acct-step{position:relative;padding:0 0 16px 24px;color:var(--c-muted);font-size:12px}.acct-step:before{content:'';position:absolute;left:4px;top:4px;width:8px;height:8px;border-radius:50%;background:var(--c-line)}.acct-step:after{content:'';position:absolute;left:7px;top:14px;bottom:0;width:1px;background:var(--c-line)}.acct-step:last-child:after{display:none}.acct-step.done{color:var(--c-text)}.acct-step.done:before{background:var(--c-accent);box-shadow:0 0 0 3px rgba(60,155,255,.15)}
    .acct-ledger{display:grid;grid-template-columns:1fr auto;gap:4px 12px;padding:12px 0;border-bottom:1px solid var(--c-line)}.acct-ledger:last-child{border:0}.acct-ledger .desc{font-size:12px;color:var(--c-text)}.acct-ledger .meta{font-size:10px;color:var(--c-muted)}.acct-ledger .amt{font-size:13px;text-align:right}.acct-filter{display:flex;gap:7px;overflow:auto;padding:4px 0 10px}.acct-filter button{white-space:nowrap;border-radius:99px;border:1px solid var(--c-cardline);background:var(--c-field);color:var(--c-muted);padding:7px 11px;font-size:11px}.acct-filter button.on{color:var(--c-accent);border-color:var(--c-accent)}
    .acct-vip{padding:16px;border-radius:16px;background:linear-gradient(145deg,rgba(212,177,106,.17),rgba(212,177,106,.04));border:1px solid rgba(212,177,106,.28)}
    .acct-progress{height:7px;border-radius:99px;background:var(--c-line);overflow:hidden;margin:12px 0 7px}.acct-progress i{display:block;height:100%;width:68%;background:linear-gradient(90deg,#b88a3b,#e5c57e);border-radius:99px}
    .acct-web-note{font-size:10px;color:var(--c-muted);line-height:1.45}
    @media(max-width:430px){.acct-big{font-size:27px}.acct-stat{padding:10px}.acct-currency{padding:13px}}
  `;
  document.head.appendChild(style);

  const extras = [
    ['wallet','多币种账户'],['ledger','资金流水'],['transfer','资金划转'],['earnings','账户收益'],
    ['fundrequest','冻结 / 解冻'],['account','账户状态'],['vip','VIP 等级'],
    ['permissions','账户权限'],['sessions','登录安全'],['recover','找回密码'],
    ['login','登录'],['register','注册账户'],['kyc','实名认证'],['bank','银行卡'],
    ['password','修改密码'],['requests','我的申请'],['deposit','存款'],['withdraw','提现']
  ];
  const phones = document.getElementById('phones');
  extras.forEach(([id,label])=>{
    if(document.getElementById('f-'+id)) return;
    phones.insertAdjacentHTML('beforeend', `<figure class="fg" id="f-${id}"><div class="ph"><div class="pv" id="v-${id}"></div><div class="mask" id="m-${id}"></div></div><figcaption>${label}</figcaption></figure>`);
  });

  const currencies = [
    {code:'MXN',name:'墨西哥比索',avail:'147,000.00',frozen:'12,000.00',occupied:'8,420.00',total:'167,420.00',profit:'4,280.50',floating:'351.20'},
    {code:'USD',name:'美元',avail:'18,420.55',frozen:'1,250.00',occupied:'829.45',total:'20,500.00',profit:'812.40',floating:'124.85'},
    {code:'USDT',name:'Tether USD',avail:'7,800.00',frozen:'500.00',occupied:'200.00',total:'8,500.00',profit:'92.10',floating:'18.00'}
  ];
  const renderCurrency = c => `<div class="acct-currency"><div class="acct-currency-head"><div><span class="acct-coin">${c.code}</span><span class="acct-code">${c.name}</span></div><span class="k">总额 ${c.total}</span></div><div class="acct-grid"><div class="acct-stat"><div class="k">可用余额</div><div class="v">${c.avail}</div></div><div class="acct-stat"><div class="k">冻结余额</div><div class="v">${c.frozen}</div></div><div class="acct-stat"><div class="k">订单占用</div><div class="v">${c.occupied}</div></div><div class="acct-stat"><div class="k">累计收益 / 浮动收益</div><div class="v" style="color:var(--c-accent)">${c.profit} <span class="k">/ ${c.floating}</span></div></div></div></div>`;

  R.wallet = () => page('多币种账户','余额与收益分币种展示',
    card(`<div class="acct-hero"><div class="k">账户总资产 · 按币种分别记账</div><div class="acct-big">MXN 167,420.00</div><div class="acct-web-note" style="margin-top:4px">USD 20,500.00　·　USDT 8,500.00</div><div class="acct-actions"><button class="acct-action" data-a="go" data-v="transfer">⇄<small>账户划转</small></button><button class="acct-action" data-a="go" data-v="ledger">≡<small>资金流水</small></button><button class="acct-action" data-a="go" data-v="earnings">↗<small>收益明细</small></button></div></div>`)+
    currencies.map(renderCurrency).join('')+
    card(`<div class="acct-note">余额构成：可用余额 + 冻结余额 + 订单占用余额 = 总余额。MXN、USD 与 USDT 不进行未经用户确认的自动换算。</div>`)+
    card(`<div class="acct-row"><span>冻结或解冻资金</span><button class="b2 sm2" data-a="go" data-v="fundrequest">管理 ›</button></div><div class="acct-row"><span>资金变动记录</span><button class="b2 sm2" data-a="go" data-v="ledger">查看全部 ›</button></div>`),
    btn2('返回资产总览','go','assets'));

  const ledgers = [
    ['划转','账户间划转 · USD → USDT','2026-12-06 14:28','+250.00','USDT'],
    ['冻结','订单占用 · MXN','2026-12-06 12:16','−8,420.00','MXN'],
    ['收益','已结算收益 · USD','2026-12-05 18:42','+32.80','USD'],
    ['入金','链上入账 · USDT','2026-12-05 09:21','+1,000.00','USDT'],
    ['解冻','订单撤销 · MXN','2026-12-04 16:03','+1,200.00','MXN'],
    ['费用','交易服务费 · USD','2026-12-04 11:48','−4.20','USD']
  ];
  R.ledger = () => {
    const f=S.f.ledger||'全部', rows=ledgers.filter(x=>f==='全部'||x[0]===f);
    return page('资金流水','所有余额变动均可追溯到流水',card(`<div class="acct-filter">${['全部','划转','冻结','解冻','收益','入金','费用'].map(x=>`<button class="${f===x?'on':''}" data-a="ledtab" data-v="${x}">${x}</button>`).join('')}</div>${rows.length?rows.map(x=>`<div class="acct-ledger"><div class="desc">${x[1]}</div><div class="amt" style="color:${x[3][0]==='+'?'var(--c-accent)':'var(--c-text)'}">${x[3]} ${x[4]}</div><div class="meta">${x[2]} · ${x[0]}</div><div class="meta" style="text-align:right">流水已记账</div></div>`).join(''):'<div class="nt">暂无该类型流水</div>'}`)+card(`<div class="acct-note">流水记录为只增不改的账务凭证。冻结、解冻、扣减、增加与划转均须先生成对应资金流水，不直接改写余额。</div>`),btn2('返回多币种账户','go','wallet'));
  };
  R.transfer = () => S.f.transfer==='submitted'
    ? submitted('资金划转','划转申请已提交','系统将按资金流水完成记账；余额不会被页面直接修改',[['划出账户','USD · 可用 18,420.55'],['划入账户','USDT · 可用 7,800.00'],['申请金额','250.00 USD'],['状态','待处理']],[['accent','申请已创建','等待账务处理'],['gold','生成资金流水','处理成功后记账'],['muted','余额更新','以流水处理结果为准']])
    : page('账户间划转','在本人 MXN / USD / USDT 账户之间转移',card(`<div class="acct-row"><span>划出账户</span><span>USD · 可用 18,420.55</span></div>`)+card(`<div class="acct-row"><span>划入账户</span><span>USDT · 可用 7,800.00</span></div>`)+card(inp('划转金额（USD）','250.00','请输入金额')+inp('备注（选填）','','例如：兑换后转入'),'fm')+card(`<div class="acct-row"><span>预计到账</span><span>250.00 USDT</span></div><div class="acct-row"><span>手续费</span><span>0.00</span></div>`)+card(`<div class="acct-note">提交后由账务服务创建划转流水并按流水记账。本原型仅演示界面，不执行真实资金划转，也不会直接修改余额。</div>`),btn2('确认划转','fx','transfer:submitted'));

  R.earnings = () => page('账户收益','按币种统计，收益不是可用余额',
    card(`<div class="acct-hero"><div class="k">累计收益 · USD账户</div><div class="acct-big">+812.40 USD</div><div class="acct-web-note">本月 +126.30 USD　·　今日 +18.75 USD</div></div>`)+
    card(`<div class="acct-row"><span>累计收益</span><span style="color:var(--c-accent)">+812.40 USD</span></div><div class="acct-row"><span>浮动收益</span><span style="color:var(--c-accent)">+124.85 USD</span></div><div class="acct-row"><span>已实现收益</span><span>+687.55 USD</span></div><div class="acct-row"><span>MXN 累计收益</span><span>+4,280.50 MXN</span></div><div class="acct-row"><span>USDT 累计收益</span><span>+92.10 USDT</span></div>`)+
    card(`<div class="acct-note">累计收益与浮动收益按币种分开核算。浮动收益随持仓估值变化，不等同于已结算或可提现金额。</div>`),btn2('查看收益流水','go','ledger'));

  R.fundrequest = () => S.f.fundreq==='submitted'
    ? submitted('资金操作申请','申请已提交','资金操作须经账务流水处理，余额仅以流水记账结果为准',[['申请类型','冻结 / 解冻资金'],['申请账户','USD'],['状态','待处理']],[['accent','申请已提交','等待审核'],['gold','流水待创建','审批后进入账务流程'],['muted','余额状态','以流水记账结果为准']])
    : page('冻结 / 解冻资金','资金保护操作会生成独立流水',card(`<div class="acct-row"><span>账户</span><span>USD · 可用 18,420.55</span></div>`)+card(`<div class="acct-filter">${['冻结资金','解冻资金'].map(x=>`<button class="${(S.f.frmode||'冻结资金')===x?'on':''}" data-a="frmode" data-v="${x}">${x}</button>`).join('')}</div>`+inp('金额（USD）','500.00')+inp('操作原因','','请输入原因'),'fm')+card(`<div class="acct-note">本界面不直接改余额。提交后由账务服务校验可用 / 冻结余额并创建冻结或解冻资金流水。</div>`),btn2('提交资金操作申请','fx','fundreq:submitted'));

  R.account = () => page('账户状态','状态由平台合规与账户策略管理',card(`<div class="acct-row"><span>当前状态</span><span class="acct-state">ACTIVE</span></div><div class="acct-row"><span>实名认证</span><span>已通过 · KYC_APPROVED</span></div><div class="acct-row"><span>登录保护</span><span>正常</span></div>`)+card(`<div class="acct-timeline"><div class="acct-step done"><b>REGISTERED</b><div class="cap">账户已创建</div></div><div class="acct-step done"><b>KYC_PENDING</b><div class="cap">身份资料已提交</div></div><div class="acct-step done"><b>KYC_APPROVED</b><div class="cap">实名审核通过</div></div><div class="acct-step done"><b>ACTIVE</b><div class="cap">账户可正常使用</div></div><div class="acct-step"><b>FROZEN</b><div class="cap">触发风控或合规审核时限制交易 / 资金操作</div></div><div class="acct-step"><b>CLOSED</b><div class="cap">账户关闭后不可登录，依规处理剩余资产</div></div></div>`)+card(`<div class="acct-note">账户状态变更由服务端授权规则控制；前台仅展示状态、可用功能及后续指引。若账户被冻结或关闭，请联系官方客服。</div>`),btn2('安全与权限','go','permissions'));

  R.vip = () => page('VIP 等级','等级权益与成长进度',card(`<div class="acct-vip"><div class="acct-row" style="border:0;padding:0"><div><div class="k">当前等级</div><div style="font-size:22px;color:var(--c-vip);margin-top:5px">VIP 2 · 尊享</div></div><span class="tag" style="color:var(--c-vip);border-color:rgba(212,177,106,.3)">有效</span></div><div class="acct-progress"><i></i></div><div class="acct-web-note">距离 VIP 3 还需 32,000 MXN 资产成长值</div></div>`)+card(`<div class="acct-row"><span>专属客户支持</span><span>已开通</span></div><div class="acct-row"><span>交易费率折扣</span><span>9 折</span></div><div class="acct-row"><span>每日转账额度</span><span>提升额度</span></div><div class="acct-row"><span>等级评定时间</span><span>每月 1 日</span></div>`)+card(`<div class="acct-note">VIP 等级由平台规则评定，权益以服务端实际授权为准。等级变化不会直接改变账户余额。</div>`),btn2('查看账户权限','go','permissions'));

  R.permissions = () => page('账户权限','基于账户状态、KYC 与 VIP 等级实时授权',card(`<div class="acct-row"><span>登录与个人资料</span><span style="color:var(--c-accent)">允许</span></div><div class="acct-row"><span>查看 MXN / USD / USDT 余额</span><span style="color:var(--c-accent)">允许</span></div><div class="acct-row"><span>账户间划转</span><span style="color:var(--c-accent)">允许 · 需验证</span></div><div class="acct-row"><span>提交冻结 / 解冻申请</span><span style="color:var(--c-accent)">允许 · 受风控校验</span></div><div class="acct-row"><span>提现</span><span style="color:var(--c-accent)">允许 · KYC 已通过</span></div><div class="acct-row"><span>管理其他用户 / 调整权限</span><span style="color:var(--c-muted)">无权限</span></div>`)+card(`<div class="acct-note">权限不在客户端自行授予或撤销。任何请求都须由服务端基于用户状态、VIP 等级、KYC 结果和角色策略再次校验。</div>`),btn2('查看账户状态','go','account'));

  R.sessions = () => page('登录安全','设备与访问令牌状态',card(`<div class="acct-row"><span>当前账户</span><span>${U.mail}</span></div><div class="acct-row"><span>本次登录</span><span>本设备 · 当前活跃</span></div><div class="acct-row"><span>访问会话</span><span>安全有效</span></div><div class="acct-row"><span>令牌过期时间</span><span>约 18 分钟后</span></div>`)+card(`<div class="acct-note">访问令牌与刷新令牌由客户端安全存储及认证服务管理；页面不会显示令牌明文。令牌刷新失败时需重新登录。</div>`)+card(`<div class="acct-row"><span>修改登录密码</span><button class="b2 sm2" data-a="go" data-v="password">修改 ›</button></div><div class="acct-row"><span>实名认证</span><button class="b2 sm2" data-a="go" data-v="kyc">查看 ›</button></div>`),btn2('刷新登录状态','tip','已安全请求刷新令牌（演示）','sec')+btn2('退出登录','logout','','sec'));

  R.recover = () => S.f.recover==='submitted'
    ? submitted('重置密码','重置邮件已发送','请检查注册邮箱，并在有效期内完成验证',[['邮箱',U.mail],['验证码有效期','10 分钟'],['安全提醒','请勿向他人透露验证码']],[['accent','邮件已发送','如未收到请检查垃圾邮件'],['gold','完成身份验证','使用邮箱验证码'],['muted','设置新密码','确认后重新登录']])
    : page('找回密码','通过已验证邮箱重置登录凭证',card(inp('注册邮箱',U.mail,'请输入注册邮箱')+inp('邮箱验证码','','6 位验证码')+card(`<div class="acct-note">验证码仅用于本次密码找回。若邮箱不可用，请通过官方客服完成身份核验。</div>`),'fm'),btn2('发送验证码并继续','fx','recover:submitted'));

  const oldLogin=R.login;
  R.login=()=>oldLogin().replace('data-a="tip" data-v="请联系客服找回密码">忘记密码？联系客服','data-a="go" data-v="recover">忘记密码？');
  const oldMe=R.me;
  R.me=()=>`<div class="s"><div style="display:flex;justify-content:space-between;align-items:center;padding:14px 20px 4px"><span style="font-size:25px;color:var(--c-text)">我的账户</span><button class="hit" data-a="go" data-v="sessions" aria-label="安全">${I('lock',22)}</button></div></div><div class="sc" data-ptr><div class="s" style="padding:10px 16px 14px"><div class="acct-hero"><div style="display:flex;align-items:center;gap:12px"><div style="width:48px;height:48px;border-radius:50%;display:grid;place-items:center;color:var(--c-vip);border:1px solid var(--c-vip);font-size:19px">L</div><div style="flex:1"><div style="font-size:17px;color:var(--c-text)">Lin Wei</div><div class="k" style="margin-top:4px">账户 ID 8820 3315</div></div><span class="acct-state">ACTIVE</span></div><div style="display:flex;gap:8px;margin-top:12px"><span class="stt" style="color:var(--c-vip)">VIP 2 · 尊享</span><span class="stt" style="color:var(--c-accent)">KYC 已通过</span></div></div><div class="acct-grid"><div class="acct-stat"><div class="k">账户身份</div><div class="v">${U.mail}</div></div><div class="acct-stat"><div class="k">实名状态</div><div class="v">KYC_APPROVED</div></div></div></div><div class="s" style="padding:0 16px 12px"><div class="acct-actions"><button class="acct-action" data-a="go" data-v="wallet">◈<small>多币种账户</small></button><button class="acct-action" data-a="go" data-v="transfer">⇄<small>账户划转</small></button><button class="acct-action" data-a="go" data-v="ledger">≡<small>资金流水</small></button></div></div><div class="s" style="padding:0 16px 18px">${card(`<div class="acct-row"><span>个人资料与账户状态</span><button class="b2 sm2" data-a="go" data-v="account">查看 ›</button></div><div class="acct-row"><span>实名认证</span><button class="b2 sm2" data-a="go" data-v="kyc">管理 ›</button></div><div class="acct-row"><span>VIP 等级与权益</span><button class="b2 sm2" data-a="go" data-v="vip">查看 ›</button></div><div class="acct-row"><span>账户权限</span><button class="b2 sm2" data-a="go" data-v="permissions">查看 ›</button></div><div class="acct-row"><span>登录安全 / 令牌状态</span><button class="b2 sm2" data-a="go" data-v="sessions">管理 ›</button></div><div class="acct-row"><span>修改登录密码</span><button class="b2 sm2" data-a="go" data-v="password">修改 ›</button></div>`)}${card(`<div class="acct-row"><span>找回密码</span><button class="b2 sm2" data-a="go" data-v="recover">开始 ›</button></div><div class="acct-row"><span>我的申请与处理进度</span><button class="b2 sm2" data-a="go" data-v="requests">查看 ›</button></div>`)}</div></div>${nav('me')}`;

  const oldAssets=R.assets;
  R.assets=()=>oldAssets().replace('<div class="sc" data-ptr>','<div class="sc" data-ptr><div class="s" style="padding:0 16px 12px"><button class="acct-action" style="width:100%;text-align:left" data-a="go" data-v="wallet">◈　MXN / USD / USDT 多币种账户<small>余额构成、收益、资金划转与资金流水　›</small></button></div>');

  document.addEventListener('click',e=>{
    const t=e.target.closest('[data-a]'); if(!t) return;
    if(t.dataset.a==='ledtab'){S.f.ledger=t.dataset.v;paint('ledger');}
    if(t.dataset.a==='frmode'){S.f.frmode=t.dataset.v;paint('fundrequest');}
  });

  ['wallet','ledger','transfer','earnings','fundrequest','account','vip','permissions','sessions','recover','login','register','kyc','bank','password','requests','deposit','withdraw'].forEach(k=>{if(R[k]) paint(k)});
  paint('assets'); paint('me');
})();
