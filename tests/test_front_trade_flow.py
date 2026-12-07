"""前台交易页买入/卖出回归测试。

适配对象：public/client/demo.html
当前页面是外层 HTML + 同源 iframe.srcdoc，不使用 React/Vue 路由。

运行：
    pip install pytest pytest-playwright
    python -m playwright install chromium
    python -m pytest -q tests/test_front_trade_flow.py

说明：
- 选择器按当前源码适配：.buy、.sell、.pill、.cta-buy，以及交易 iframe 内第 2/3 个 input。
- 业务契约测试预期在当前未修复源码上失败；修复买卖逻辑后应全部通过。
- 本脚本只测试本地演示页，不提交真实交易。
"""

import json
import os
import re
from urllib.parse import quote, unquote, urlsplit

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, FrameLocator, expect


BASE_URL = os.getenv("FRONT_BASE_URL", "http://127.0.0.1:8000")
FILE_NAME = os.getenv("FRONT_FILE", "client/demo.html")


@pytest.fixture
def trade_frame(page: Page) -> FrameLocator:
    """打开入口页，并通过当前外层导航进入交易 iframe。"""
    url = f"{BASE_URL.rstrip('/')}/{quote(FILE_NAME, safe='/')}"

    page.add_init_script("if (!localStorage.getItem('__front_test_initialized')) { localStorage.clear(); sessionStorage.clear(); localStorage.setItem('__front_test_initialized', '1'); }")
    page.goto(url, wait_until="networkidle")

    iframe = page.locator("iframe#v")
    expect(iframe).to_have_count(1)
    frame = iframe.content_frame

    # 当前入口页外层导航中的“交易”按钮会替换 iframe.srcdoc。
    frame.get_by_text("交易", exact=True).first.click()
    expect(frame.locator("body")).to_contain_text("下单")
    # title 元素在部分 Chromium 版本中 textContent 为空，使用 JS document.title 读取。
    title = None
    for _ in range(10):
        try:
            title = frame.locator("html").evaluate("() => document.title")
        except PlaywrightError:
            page.wait_for_timeout(50)
            continue
        if title == "Trade 交易页":
            break
        page.wait_for_timeout(50)
    assert title == "Trade 交易页"
    return frame


def button(frame: FrameLocator, text: str):
    """使用当前页面真实按钮文案定位，避免依赖按钮序号。"""
    return frame.get_by_role("button", name=text, exact=True)


def trade_inputs(frame: FrameLocator):
    """当前交易页输入框：第 1 个是搜索/隐藏输入，第 2 个数量，第 3 个价格。"""
    inputs = frame.locator("input")
    return inputs.nth(1), inputs.nth(2)


def selected(button_locator):
    """统一读取当前源码使用的 .on 类；修复后也可兼容 aria-pressed。"""
    return button_locator.get_attribute("class") or ""


ON_CLASS = re.compile(r"(?:^|\s)on(?:\s|$)")


def feedback_locator(frame: FrameLocator):
    """兼容修复方案可能使用的 status、alert、toast 或显式反馈节点。"""
    return frame.locator(
        '[role="alert"], [role="status"], #order-feedback, .toast'
    ).last


def test_trade_iframe_and_current_selectors_are_reachable(trade_frame: FrameLocator):
    """基础适配检查：确认测试进入的确实是当前交易 iframe。"""
    expect(trade_frame.locator("body")).to_contain_text("NVDA")
    expect(button(trade_frame, "买入")).to_have_count(1)
    expect(button(trade_frame, "卖出")).to_have_count(1)
    expect(button(trade_frame, "市价")).to_have_count(1)
    expect(button(trade_frame, "限价")).to_have_count(1)
    expect(button(trade_frame, "止损")).to_have_count(1)
    expect(button(trade_frame, "确认买入")).to_have_count(1)

    qty, price = trade_inputs(trade_frame)
    expect(qty).to_have_value("120")
    expect(price).to_have_value("$131.50")


def test_default_buy_state_is_explicit(trade_frame: FrameLocator):
    """回归契约：默认方向必须明确是买入，而不是只有静态按钮。"""
    buy = button(trade_frame, "买入")
    sell = button(trade_frame, "卖出")
    submit = button(trade_frame, "确认买入")

    # 当前源码初始买入按钮尚未带 .on；修复后应满足以下业务契约。
    expect(buy).to_have_class(ON_CLASS)
    expect(sell).not_to_have_class(ON_CLASS)
    expect(submit).to_have_text("确认买入")


def test_switching_to_sell_updates_direction_and_submit_label(
    trade_frame: FrameLocator,
):
    """卖出必须改变选中状态和确认文案，不能仍然显示确认买入。"""
    buy = button(trade_frame, "买入")
    sell = button(trade_frame, "卖出")

    sell.click()

    expect(sell).to_have_class(ON_CLASS)
    expect(buy).not_to_have_class(ON_CLASS)

    # 当前页面没有“确认卖出”按钮；修复后应动态改名，而不是继续查找确认买入。
    expect(button(trade_frame, "确认卖出")).to_have_count(1)
    expect(button(trade_frame, "确认买入")).to_have_count(0)


def test_buy_and_sell_are_mutually_exclusive(trade_frame: FrameLocator):
    """两个交易方向必须互斥。"""
    buy = button(trade_frame, "买入")
    sell = button(trade_frame, "卖出")

    sell.click()
    expect(sell).to_have_class(ON_CLASS)
    expect(buy).not_to_have_class(ON_CLASS)

    buy.click()
    expect(buy).to_have_class(ON_CLASS)
    expect(sell).not_to_have_class(ON_CLASS)


def test_order_type_state_is_mutually_exclusive(trade_frame: FrameLocator):
    """市价/限价/止损应保持一个明确的当前类型。"""
    market = button(trade_frame, "市价")
    limit = button(trade_frame, "限价")
    stop = button(trade_frame, "止损")

    limit.click()
    expect(limit).to_have_class(ON_CLASS)
    expect(market).not_to_have_class(ON_CLASS)
    expect(stop).not_to_have_class(ON_CLASS)

    market.click()
    expect(market).to_have_class(ON_CLASS)
    expect(limit).not_to_have_class(ON_CLASS)
    expect(stop).not_to_have_class(ON_CLASS)


def test_quantity_and_price_can_be_filled_using_current_inputs(
    trade_frame: FrameLocator,
):
    """保留当前已确认可编辑的输入框位置，避免测试误把输入问题当业务问题。"""
    qty, price = trade_inputs(trade_frame)
    qty.fill("10")
    price.fill("$131.85")
    expect(qty).to_have_value("10")
    expect(price).to_have_value("$131.85")


def test_zero_quantity_is_rejected(trade_frame: FrameLocator):
    """数量为 0 时不得创建订单，并应给出可观察的错误反馈。"""
    qty, price = trade_inputs(trade_frame)
    qty.fill("0")
    price.fill("$131.85")

    submit = button(trade_frame, "确认买入")
    submit.click()

    feedback = feedback_locator(trade_frame)
    expect(feedback).to_contain_text("数量")

    orders = trade_frame.locator("html").evaluate("() => window.__demoOrders || []")
    assert orders == [], "非法数量不应创建模拟订单"


def test_buy_submission_creates_buy_order(trade_frame: FrameLocator):
    """确认买入必须生成 side=buy、pending 状态的模拟订单。"""
    qty, price = trade_inputs(trade_frame)
    qty.fill("10")
    price.fill("$131.85")

    button(trade_frame, "确认买入").click()

    feedback = feedback_locator(trade_frame)
    expect(feedback).to_contain_text("买入")

    orders = trade_frame.locator("html").evaluate("() => window.__demoOrders || []")
    assert len(orders) == 1
    assert orders[0]["side"] == "buy"
    assert orders[0]["symbol"] == "NVDA"
    assert orders[0]["qty"] == 10
    assert orders[0]["status"] == "pending"


def test_sell_submission_creates_sell_order(trade_frame: FrameLocator):
    """切换卖出后提交必须生成 side=sell，而不能复用买入方向。"""
    button(trade_frame, "卖出").click()
    expect(button(trade_frame, "确认卖出")).to_have_count(1)

    qty, price = trade_inputs(trade_frame)
    qty.fill("10")
    price.fill("$131.85")
    button(trade_frame, "确认卖出").click()

    feedback = feedback_locator(trade_frame)
    expect(feedback).to_contain_text("卖出")

    orders = trade_frame.locator("html").evaluate("() => window.__demoOrders || []")
    assert len(orders) == 1
    assert orders[0]["side"] == "sell"
    assert orders[0]["symbol"] == "NVDA"
    assert orders[0]["qty"] == 10
    assert orders[0]["status"] == "pending"


@pytest.mark.parametrize("invalid_price", ["-131.50", "$0"])
def test_limit_order_rejects_nonpositive_price(page, trade_frame, invalid_price):
    button(trade_frame, "限价").click()
    quantity, price = trade_inputs(trade_frame)
    before = demo_state(page)
    quantity.fill("10")
    price.fill(invalid_price)
    button(trade_frame, "确认买入").click()
    expect(feedback_locator(trade_frame)).to_contain_text("请输入大于 0 的价格")
    assert demo_state(page) == before


def test_fast_repeat_confirmation_reserves_cash_only_once(page, trade_frame):
    quantity, _ = trade_inputs(trade_frame)
    quantity.fill("10")
    before = demo_state(page)
    submit = button(trade_frame, "确认买入")
    submit.dblclick()
    expect(feedback_locator(trade_frame)).to_contain_text("演示订单已创建")
    state = demo_state(page)
    assert len(state["orders"]) == 1
    assert state["cash"]["frozen"] == state["orders"][0]["reserved"]
    assert state["cash"]["available"] + state["cash"]["frozen"] == before["cash"]["available"]
    expect(submit).to_be_enabled(timeout=2000)


def test_demo_does_not_expose_order_api_with_old_preview_settings(page, trade_frame):
    page.evaluate("""() => {
        localStorage.setItem('ui.trade.apiBase', 'https://trading.invalid');
        localStorage.setItem('ui.trade.accessToken', 'fixture');
        localStorage.setItem('ui.trade.accountId', 'fixture');
    }""")
    writes = []

    def block_writes(route):
        if route.request.method not in {"GET", "HEAD", "OPTIONS"}:
            writes.append(route.request.method)
            route.abort()
        else:
            route.continue_()

    page.route("**/*", block_writes)
    page.reload(wait_until="domcontentloaded")
    frame = page.frame_locator("#v")
    frame.get_by_role("complementary").get_by_role("button", name="交易", exact=True).click()
    button(frame, "确认买入").click()
    expect(feedback_locator(frame)).to_contain_text("演示订单已创建")
    assert demo_state(page)["orders"][0]["side"] == "buy"
    assert page.evaluate("() => typeof window.__tradeApi") == "undefined"
    assert not writes


def test_trade_flow_has_no_runtime_errors_or_order_api_request(page: Page, trade_frame):
    """本地原型交易流程不应有 JS 错误，也不应误发真实订单 API。"""
    page_errors = []
    order_requests = []
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    page.on(
        "request",
        lambda request: order_requests.append(request.url)
        if request.method in {"POST", "PUT", "PATCH"}
        and "/api/" in request.url
        else None,
    )

    button(trade_frame, "卖出").click()
    # 当前源码仍显示确认买入；兼容探测，让前面的专用测试报告方向缺陷。
    submit = button(trade_frame, "确认卖出")
    if submit.count() == 0:
        submit = button(trade_frame, "确认买入")
    submit.click()

    assert page_errors == [], "交易流程出现 JavaScript 错误：\n" + "\n".join(page_errors)
    assert order_requests == [], "静态演示页不应向真实订单 API 发起请求"


def go_to_tab(frame: FrameLocator, name: str):
    """通过 iframe 内的共享导航切换到委托、持仓或资金页。"""
    navigation = frame.get_by_role("complementary")
    navigation.get_by_role("button", name=name, exact=True).click()
    expect(frame.locator("#demo-ledger-panel h2")).to_contain_text(name)


def demo_state(page: Page):
    return page.evaluate("() => JSON.parse(localStorage.getItem('ui.trade.demo.v2'))")


def test_offline_navigation_keeps_destination_when_labels_are_translated(page: Page, trade_frame: FrameLocator):
    rail = trade_frame.get_by_role("complementary")
    page.get_by_role("button", name="Español · MX").click()
    orders = rail.get_by_role("button", name="Órdenes", exact=True)
    expect(orders).to_have_attribute("data-demo-route", "orders")
    orders.click()
    expect(trade_frame.locator("#demo-ledger-panel h2")).to_contain_text("委托")
    page.get_by_role("button", name="中文", exact=True).click()
    expect(rail.get_by_role("button", name="资金", exact=True)).to_have_attribute("data-demo-route", "funds")
    go_to_tab(trade_frame, "资金")


def test_order_persists_across_tab_switch_and_reload(page: Page, trade_frame: FrameLocator):
    """新订单离开交易页、刷新入口后仍应存在于本地演示委托。"""
    qty, price = trade_inputs(trade_frame)
    qty.fill("10")
    price.fill("$131.85")
    button(trade_frame, "确认买入").click()
    page.wait_for_timeout(150)

    go_to_tab(trade_frame, "委托")
    expect(trade_frame.locator("#demo-ledger-panel")).to_contain_text("OD-DEMO-0001")
    expect(trade_frame.locator("#demo-ledger-panel")).to_contain_text("待处理")

    page.reload(wait_until="networkidle")
    refreshed = page.locator("iframe").content_frame
    go_to_tab(refreshed, "委托")
    expect(refreshed.locator("#demo-ledger-panel")).to_contain_text("OD-DEMO-0001")
    expect(refreshed.locator("#demo-ledger-panel")).to_contain_text("买入")


def test_cancel_releases_frozen_cash_and_updates_order_status(
    page: Page, trade_frame: FrameLocator
):
    """撤单必须转为已撤单，并释放买入订单冻结的模拟资金。"""
    qty, price = trade_inputs(trade_frame)
    qty.fill("10")
    price.fill("$131.85")
    button(trade_frame, "确认买入").click()
    page.wait_for_timeout(150)

    state = demo_state(page)
    assert state["cash"]["frozen"] > 0
    go_to_tab(trade_frame, "委托")
    trade_frame.locator('[data-demo-action="cancel"]').click()
    expect(trade_frame.locator("#demo-ledger-panel")).to_contain_text("已撤单")

    go_to_tab(trade_frame, "资金")
    expect(trade_frame.locator("#demo-ledger-panel")).to_contain_text("冻结余额：0.00 USD")
    expect(trade_frame.locator("#demo-ledger-panel")).to_contain_text("可用余额：100000.00 USD")


def test_sell_without_available_position_is_rejected(page: Page, trade_frame: FrameLocator):
    """卖出数量超过可用持仓时不得创建订单。"""
    button(trade_frame, "卖出").click()
    qty, price = trade_inputs(trade_frame)
    qty.fill("101")
    price.fill("$131.85")
    button(trade_frame, "确认卖出").click()

    expect(feedback_locator(trade_frame)).to_contain_text("可卖持仓不足")
    assert demo_state(page)["orders"] == []


def test_lifecycle_fill_updates_position_and_order_status(
    page: Page, trade_frame: FrameLocator
):
    """本地演示生命周期支持部分成交/完全成交，并同步持仓。"""
    qty, price = trade_inputs(trade_frame)
    qty.fill("10")
    price.fill("$131.85")
    button(trade_frame, "确认买入").click()
    page.wait_for_timeout(150)
    order_id = demo_state(page)["orders"][0]["id"]

    assert page.evaluate("([id, status]) => window.__demoTransitionOrder(id, status)", [order_id, "partially_filled"])
    state = demo_state(page)
    assert state["orders"][0]["status"] == "partially_filled"
    assert state["positions"]["NVDA"]["quantity"] == 105

    assert page.evaluate("([id, status]) => window.__demoTransitionOrder(id, status)", [order_id, "filled"])
    state = demo_state(page)
    assert state["orders"][0]["status"] == "filled"
    assert state["positions"]["NVDA"]["quantity"] == 110
    assert state["cash"]["frozen"] == 0


def test_partial_buy_and_sell_settle_cash_and_fees(page: Page, trade_frame: FrameLocator):
    def submit(side):
        button(trade_frame, side).click()
        qty, price = trade_inputs(trade_frame)
        qty.fill("2")
        price.fill("$131.85")
        button(trade_frame, "确认" + side).click()
        expect(feedback_locator(trade_frame)).to_contain_text(side + "演示订单已创建")
        return demo_state(page)["orders"][0]["id"]

    def transition(order, status):
        return page.evaluate("([id, status]) => window.__demoTransitionOrder(id, status)", [order, status])

    buy = submit("买入")
    assert demo_state(page)["cash"] == {"available": 99735.30, "frozen": 264.70}
    assert transition(buy, "partially_filled")
    assert demo_state(page)["cash"]["frozen"] == 131.85
    assert transition(buy, "filled")
    assert demo_state(page)["positions"]["NVDA"]["quantity"] == 102
    assert demo_state(page)["cash"] == {"available": 99735.30, "frozen": 0}

    sell = submit("卖出")
    assert transition(sell, "partially_filled")
    assert demo_state(page)["cash"]["available"] == 99866.15
    assert transition(sell, "filled")
    assert not transition(sell, "filled")
    assert not transition(sell, "rejected")
    assert demo_state(page)["cash"] == {"available": 99998.00, "frozen": 0}
    position = demo_state(page)["positions"]["NVDA"]
    assert (position["quantity"], position["available"], position["frozen"]) == (100, 100, 0)

    go_to_tab(trade_frame, "委托")
    for order in (buy, sell):
        expect(trade_frame.locator(f'[data-demo-order="{order}"]')).to_contain_text("已成交")
    go_to_tab(trade_frame, "资金")
    expect(trade_frame.locator("#demo-ledger-panel")).to_contain_text("可用余额：99998.00 USD")


def test_buying_power_validation_blocks_overlarge_order(
    page: Page, trade_frame: FrameLocator
):
    """超过演示账户购买力的买入应被客户端校验拦截。"""
    qty, price = trade_inputs(trade_frame)
    qty.fill("10000")
    price.fill("$131.85")
    button(trade_frame, "确认买入").click()

    expect(feedback_locator(trade_frame)).to_contain_text("购买力不足")
    assert demo_state(page)["orders"] == []


def test_tradingview_free_chart_is_embedded_without_order_api(page: Page, trade_frame: FrameLocator):
    """行情图表使用免费 TradingView widget，且不等同于真实交易 API。"""
    expect(page.locator("#tv-free-chart")).to_have_count(1)
    widget = page.locator('#tv-free-chart iframe[title*="TradingView widget"]')
    expect(widget).to_be_visible(timeout=15000)
    assert widget.evaluate("node => Boolean(node.closest('.tradingview-widget-container'))")
    assert widget.bounding_box()["height"] >= 360
    # TradingView replaces its loader script with the configured chart iframe.
    config = json.loads(unquote(urlsplit(widget.get_attribute("src")).fragment))
    assert config["symbol"] == "NASDAQ:AAPL"
    for study in (
        "MASimple@tv-basicstudies",
        "MAExp@tv-basicstudies",
        "RSI@tv-basicstudies",
        "MACD@tv-basicstudies",
        "BB@tv-basicstudies",
        "Stochastic@tv-basicstudies",
        "Volume@tv-basicstudies",
        "IchimokuCloud@tv-basicstudies",
    ):
        assert study in config["studies"]
    assert json.loads(config["studies_overrides"]) == {
        "moving average.length": 20,
        "exponential moving average.length": 50,
        "relative strength index.length": 14,
        "bollinger bands.upper.color": "#42A5F5",
        "bollinger bands.median.color": "#FFFFFF",
        "bollinger bands.lower.color": "#FF9800",
        "bollinger bands.plots background.color": "#42A5F5",
        "bollinger bands.plots background.transparency": 92,
        "volume.volume.color.0": "#26A69A",
        "volume.volume.color.1": "#EF5350",
        "volume.volume.transparency": 25,
    }
    assert page.locator("#tv-free-chart").get_attribute("id") == "tv-free-chart"


def test_tradingview_chart_is_responsive_on_mobile(page: Page, trade_frame: FrameLocator):
    """手机宽度下图表不得超出视口或制造横向滚动。"""
    page.set_viewport_size({"width": 390, "height": 844})
    chart = page.locator("#tv-free-chart")
    box = chart.bounding_box()
    assert box is not None
    assert box["width"] <= 390
    assert box["x"] >= 0
    widget = chart.locator('iframe[title*="TradingView widget"]')
    expect(widget).to_be_visible(timeout=15_000)
    widget_box = widget.bounding_box()
    assert widget_box["width"] <= box["width"]
    assert widget_box["height"] >= 360
    assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
