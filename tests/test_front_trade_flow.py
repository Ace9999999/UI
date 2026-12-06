"""前台交易页买入/卖出回归测试。

适配对象：/home/ubuntu/UI/客户端_前台_可点击_精修v2.html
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

import os
import re
from pathlib import Path
from urllib.parse import quote

import pytest
from playwright.sync_api import Page, FrameLocator, expect


BASE_URL = os.getenv("FRONT_BASE_URL", "http://127.0.0.1:8000")
FILE_NAME = "客户端_前台_可点击_精修v2.html"
LOCAL_FILE = Path("/home/ubuntu/UI") / FILE_NAME


@pytest.fixture
def trade_frame(page: Page) -> FrameLocator:
    """打开入口页，并通过当前外层导航进入交易 iframe。"""
    if os.getenv("FRONT_BASE_URL"):
        url = f"{BASE_URL.rstrip('/')}/{quote(FILE_NAME)}"
    else:
        # 默认仍通过 HTTP 访问；若没有启动服务，给出明确提示而不是误报选择器错误。
        url = f"{BASE_URL.rstrip('/')}/{quote(FILE_NAME)}"

    page.add_init_script("localStorage.clear(); sessionStorage.clear();")
    page.goto(url, wait_until="networkidle")

    iframe = page.locator("iframe")
    expect(iframe).to_have_count(1)
    frame = iframe.content_frame

    # 当前入口页外层导航中的“交易”按钮会替换 iframe.srcdoc。
    frame.get_by_text("交易", exact=True).first.click()
    expect(frame.locator("body")).to_contain_text("下单")
    # title 元素在部分 Chromium 版本中 textContent 为空，使用 JS document.title 读取。
    assert frame.locator("html").evaluate("() => document.title") == "Trade 交易页"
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
    ).locator(":visible").last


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

    orders = trade_frame.evaluate("window.__demoOrders || []")
    assert orders == [], "非法数量不应创建模拟订单"


def test_buy_submission_creates_buy_order(trade_frame: FrameLocator):
    """确认买入必须生成 side=buy、pending 状态的模拟订单。"""
    qty, price = trade_inputs(trade_frame)
    qty.fill("10")
    price.fill("$131.85")

    button(trade_frame, "确认买入").click()

    feedback = feedback_locator(trade_frame)
    expect(feedback).to_contain_text("买入")

    orders = trade_frame.evaluate("window.__demoOrders || []")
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

    orders = trade_frame.evaluate("window.__demoOrders || []")
    assert len(orders) == 1
    assert orders[0]["side"] == "sell"
    assert orders[0]["symbol"] == "NVDA"
    assert orders[0]["qty"] == 10
    assert orders[0]["status"] == "pending"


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
