/* Local-only interaction glue for the legacy Trade iframe. Never calls an API. */
(()=>{
  const frame=document.querySelector('iframe');
  if(!frame||frame.dataset.tradeDemoOuterWatcher)return;
  frame.dataset.tradeDemoOuterWatcher='1';
  const bind=()=>{
    let d;
    try{d=frame.contentDocument}catch(_){return}
    if(!d||d.title!=='Trade 交易页'||!d.body||d.documentElement.dataset.tradeDemoOuterBound)return;
    const buy=d.querySelector('button.buy');
    const sell=d.querySelector('button.sell');
    const submit=d.querySelector('button.cta-buy');
    if(!buy||!sell||!submit)return;
    d.documentElement.dataset.tradeDemoOuterBound='1';
    const child=frame.contentWindow;
    let side='BUY';
    const select=(items,active)=>items.forEach(button=>{
      const on=button===active;
      button.classList.toggle('on',on);
      button.setAttribute('aria-pressed',String(on));
    });
    const setSide=value=>{
      side=value;
      select([buy,sell],value==='BUY'?buy:sell);
      submit.textContent=value==='BUY'?'确认买入':'确认卖出';
      submit.setAttribute('aria-label',submit.textContent);
    };
    setSide('BUY');
    buy.addEventListener('click',()=>setSide('BUY'));
    sell.addEventListener('click',()=>setSide('SELL'));
    const orderTypes=[...d.querySelectorAll('button.pill')].filter(button=>['市价','限价','止损'].includes(button.textContent.trim()));
    orderTypes.forEach(button=>button.addEventListener('click',()=>select(orderTypes,button)));
    let feedback=d.getElementById('order-feedback');
    if(!feedback){
      feedback=d.createElement('div');
      feedback.id='order-feedback';
      feedback.setAttribute('role','status');
      feedback.setAttribute('aria-live','polite');
      feedback.style.cssText='display:none;margin-top:9px;padding:9px 11px;border:1px solid rgba(255,255,255,.14);border-radius:9px;color:#dbe4ef;font-size:12px';
      submit.parentElement.insertBefore(feedback,submit);
    }
    const tell=message=>{const line=d.createElement('span');line.textContent=message;feedback.replaceChildren(line);feedback.style.display='block'};
    const hasNativeOrderFlow=Array.isArray(child.__demoOrders)||Boolean(d.querySelector('#order-submit'));
    if(!hasNativeOrderFlow)child.__demoOrders=[];
    if(!hasNativeOrderFlow)submit.addEventListener('click',event=>{
      event.preventDefault();
      const inputs=d.querySelectorAll('input');
      const quantity=Number(String(inputs[1]?.value||'').replace(/,/g,''));
      const price=Number(String(inputs[2]?.value||'').replace(/[^0-9.]/g,''));
      if(!Number.isInteger(quantity)||quantity<=0){tell('数量必须为正整数');return}
      if(!Number.isFinite(price)||price<=0){tell('价格必须大于零');return}
      const symbolNode=[...d.querySelectorAll('[data-symbol],h1,h2,h3')].find(node=>/^[A-Z][A-Z0-9.]{0,11}$/.test(node.textContent.trim()));
      const symbol=symbolNode?.textContent.trim()||'NVDA';
      child.__demoOrders.push({side:side.toLowerCase(),symbol,qty:quantity,status:'pending',price});
      tell(`${side==='BUY'?'买入':'卖出'}演示订单已创建（${symbol}）`);
    });
  };
  frame.addEventListener('load',()=>setTimeout(bind,0));
  new MutationObserver(()=>setTimeout(bind,0)).observe(frame,{attributes:true,attributeFilter:['srcdoc']});
  setTimeout(bind,0);
})();
