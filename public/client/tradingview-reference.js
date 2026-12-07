(() => {
  'use strict';

  window.mountTradingViewReference = host => {
    if (host.dataset.mounted) return;
    host.dataset.mounted = 'true';
    host.innerHTML = '<h2 style="margin:0 0 10px;font-size:15px">TradingView 免费行情图表 · Bollinger Bands · KDJ（Stochastic 近似）</h2><div class="tradingview-widget-container" style="height:430px;width:100%"><div class="tradingview-widget-container__widget" style="height:calc(100% - 32px);width:100%"></div><div style="font-size:11px;text-align:center;color:#8390a8;margin-top:8px"><a href="https://www.tradingview.com/symbols/NASDAQ-AAPL/" rel="noopener" target="_blank">AAPL by TradingView</a></div></div>';
    const container = host.querySelector('.tradingview-widget-container__widget');
    const script = host.ownerDocument.createElement('script');
    script.src = 'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js';
    script.async = true;
    script.textContent = JSON.stringify({
      autosize: true, symbol: 'NASDAQ:AAPL', interval: 'D', timezone: 'Etc/UTC', theme: 'dark', style: '1',
      locale: 'zh_CN', allow_symbol_change: true, calendar: false, hide_volume: false,
      studies: ['MASimple@tv-basicstudies', 'MAExp@tv-basicstudies', 'RSI@tv-basicstudies', 'MACD@tv-basicstudies',
        'BB@tv-basicstudies', 'Stochastic@tv-basicstudies', 'Volume@tv-basicstudies', 'IchimokuCloud@tv-basicstudies'],
      studies_overrides: JSON.stringify({
        'moving average.length': 20,
        'exponential moving average.length': 50,
        'relative strength index.length': 14,
        'bollinger bands.upper.color': '#42A5F5',
        'bollinger bands.median.color': '#FFFFFF',
        'bollinger bands.lower.color': '#FF9800',
        'bollinger bands.plots background.color': '#42A5F5',
        'bollinger bands.plots background.transparency': 92,
        'volume.volume.color.0': '#26A69A',
        'volume.volume.color.1': '#EF5350',
        'volume.volume.transparency': 25,
      }),
      support_host: 'https://www.tradingview.com',
    });
    script.addEventListener('error', () => {
      container.textContent = 'TradingView 免费图表加载失败。';
      container.setAttribute('role', 'status');
      delete host.dataset.mounted;
    });
    container.appendChild(script);
  };
})();
