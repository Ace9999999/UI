"""Responsive and public login checks for the static Trading UI bundle."""

import hashlib
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Page, expect


PUBLIC = Path(__file__).resolve().parents[1] / "public"
BASE_URL = os.getenv("FRONT_BASE_URL", "http://127.0.0.1:8000")
PUBLIC_PREVIEW = "https://trading-ui.test"
VISUAL_VIEWPORTS = [(1440, 810), (1920, 1080), (390, 844)]


def serve_static_preview(route):
    path = urlsplit(route.request.url).path
    # Serve the checked-in UI only. Protected pages keep their public lockout.
    files = {
        "/login/": "login/index.html",
        "/admin/": "admin/index.html",
        "/sub-account/": "sub-account/index.html",
        "/trading-brand.png": "trading-brand.png",
        "/pilot-preview.js": "pilot-preview.js",
        "/login/auth-ui.js": "login/auth-ui.js",
        "/workspace.css": "workspace.css",
        "/workspace.js": "workspace.js",
        "/client/pilot-ui.css": "client/pilot-ui.css",
    }
    if route.request.method == "GET" and path in files:
        route.fulfill(path=PUBLIC / files[path])
    else:
        route.abort()


def assert_no_horizontal_overflow(page: Page, width: int):
    viewport, scroll = page.evaluate(
        "() => [document.documentElement.clientWidth, document.documentElement.scrollWidth]"
    )
    assert viewport == width
    assert scroll <= width


@pytest.mark.parametrize("width", [390, 1440])
def test_public_pages_fit_viewport_and_login_cannot_send_credentials(browser, width):
    context = browser.new_context(
        viewport={"width": width, "height": 900}, is_mobile=width == 390, has_touch=width == 390
    )
    writes = []

    def serve_public(route):
        url = route.request.url
        if route.request.method not in ("GET", "HEAD", "OPTIONS"):
            writes.append(url)
            route.abort()
        else:
            serve_static_preview(route)

    with context:
        page = context.new_page()
        for route in ("/", "/client/demo.html"):
            assert page.goto(BASE_URL + route).status == 200
            assert_no_horizontal_overflow(page, width)
        if width == 390:
            expect(page.frame_locator("#v").locator("#f-market")).to_be_visible()
            page.get_by_role("button", name="Web", exact=True).click()
            page.get_by_role("button", name="App", exact=True).click()
            expect(page.frame_locator("#v").locator("#f-market")).to_be_visible()
            assert_no_horizontal_overflow(page, width)

        page.route("**/*", serve_public)
        page.add_init_script("window.UI_API_BASE = 'http://127.0.0.1:47327/api/pilot';")
        assert page.goto("https://trading-ui.test/login/?mode=pilot&apiBase=http%3A%2F%2F127.0.0.1%3A47327").status == 200
        expect(page.get_by_text("正式认证后端尚未接入，请勿输入真实账号或密码。")).to_be_visible()
        expect(page.get_by_role("button", name="登录", exact=True)).to_be_disabled()
        expect(page.get_by_label("邮箱或登录 ID")).to_be_disabled()
        expect(page.get_by_label("密码", exact=True)).to_be_disabled()
        expect(page.get_by_role("button", name="没有账户？立即注册")).to_be_hidden()
        assert_no_horizontal_overflow(page, width)
        assert not writes


@pytest.mark.parametrize(("width", "height"), VISUAL_VIEWPORTS)
def test_investment_login_visual_and_protected_workspaces(browser, width, height):
    original_logo = "70f39057bca43923b0729705558948faa10a9a82a9efb4d3d29f91217201c52b"
    assert hashlib.sha256((PUBLIC / "trading-brand.png").read_bytes()).hexdigest() == original_logo
    with browser.new_context(viewport={"width": width, "height": height},
                             is_mobile=width == 390, has_touch=width == 390,
                             reduced_motion="no-preference") as context:
        context.route(PUBLIC_PREVIEW + "/**", serve_static_preview)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        page.goto(PUBLIC_PREVIEW + "/login/")
        expect(page.locator(".panel")).to_have_css("animation-name", "rise")
        expect(page.locator(".globe-wrap")).to_have_css("animation-name", "floaty")
        expect(page.locator(".panel")).to_have_css("border-top-left-radius", "24px")
        expect(page.locator(".panel h2")).to_have_css("font-size", "40px")
        expect(page.locator(".panel h2")).to_have_css("color", "rgb(251, 251, 252)")
        expect(page.locator("body")).to_have_css("background-color", "rgb(0, 0, 0)")
        expect(page.locator("body")).to_have_css("transform", "none")
        assert page.locator("body").evaluate("node => getComputedStyle(node).fontFamily").startswith('"Noto Sans CJK SC"')
        expect(page.locator("#auth-password")).to_have_css("font-size", "16.5px")
        focus = page.get_by_role("button", name="登录", exact=True)
        expect(focus).to_be_disabled()
        expect(focus).to_be_in_viewport(ratio=1)
        expect(focus).to_have_css("background-image", "linear-gradient(rgb(247, 223, 166) 0%, rgb(232, 196, 119) 44%, rgb(205, 162, 83) 100%)")
        assert page.locator("#stars").evaluate("node => [node.width, node.height]") == [width, height]
        assert_no_horizontal_overflow(page, width)
        page.emulate_media(reduced_motion="reduce")
        expect(page.locator(".panel")).to_have_css("animation-name", "none")

        artifacts = os.getenv("PILOT_TEST_ARTIFACTS")
        for slug in ("login", "sub-account", "admin"):
            if slug != "login":
                page.goto(f"{PUBLIC_PREVIEW}/{slug}/")
                expect(page.get_by_role("status")).to_contain_text("正式认证后端尚未接入")
                expect(page.locator("#workspace-data")).to_be_hidden()
                expect(page.locator("html")).to_have_css("background-color", "rgb(10, 14, 20)")
                assert_no_horizontal_overflow(page, width)
            logo = page.get_by_role("img", name="Actinver")
            expect(logo).to_be_visible()
            assert logo.evaluate("""image => {
                const box = image.getBoundingClientRect();
                return image.complete && image.naturalWidth > 0 && box.width === 150 &&
                       Math.abs(box.height - 150 * image.naturalHeight / image.naturalWidth) < 1;
            }""")
            if artifacts:
                page.screenshot(path=Path(artifacts) / f"investment-visual-{slug}-{width}x{height}.png")
        assert errors == []


def test_mobile_simulation_updates_orders_cash_and_holdings(browser):
    context = browser.new_context(
        viewport={"width": 390, "height": 900}, is_mobile=True, has_touch=True, service_workers="block"
    )
    writes = []

    def allow_reads_only(route):
        if route.request.method not in ("GET", "HEAD", "OPTIONS"):
            writes.append(route.request.url)
            route.abort()
        else:
            route.continue_()

    with context:
        context.route("**/*", allow_reads_only)
        page = context.new_page()
        assert page.goto(BASE_URL + "/client/demo.html").status == 200
        frame = page.frame_locator("#v")
        assets_nav = frame.locator('.fg:visible button[data-a="go"][data-v="assets"]')
        home_nav = frame.locator('.fg:visible button[data-a="go"][data-v="market"]')
        cash = frame.locator("#f-assets .grid3 .v").nth(1)
        nvda = frame.locator('#f-assets .rw[data-a="sym"][data-v="NVDA"]')

        def number(locator):
            return float(locator.inner_text().replace(",", "").strip())

        def holding():
            return int(re.search(r"([\d,]+) 股", nvda.inner_text())[1].replace(",", ""))

        def place(side, label):
            home_nav.click()
            frame.locator('#f-market .rw[data-a="sym"][data-v="NVDA"]').click()
            frame.locator(f'button[data-a="trade"][data-v="{side}"]:visible').click()
            frame.locator('button[data-a="otype"][data-v="market"]:visible').click()
            frame.locator("#in-q:visible").fill("2")
            frame.locator('button[data-a="place"]:visible').click()
            frame.get_by_role("button", name="确认" + label, exact=True).click()
            order = frame.locator("#f-orders .od").first
            expect(order).to_contain_text("NVDA")
            expect(order).to_contain_text("2 / 2 股", timeout=10000)
            assets_nav.click()

        assets_nav.click()
        starting_cash, starting_position = number(cash), holding()
        place("buy", "买入")
        after_buy = number(cash)
        assert holding() == starting_position + 2
        assert after_buy < starting_cash
        place("sell", "卖出")
        assert holding() == starting_position
        assert number(cash) > after_buy
        assert not writes


@pytest.mark.parametrize("use_touch", [False, True], ids=["mouse", "touch"])
def test_mobile_duplicate_confirmation_and_cancellation_leave_cash_and_position_unchanged(browser, use_touch):
    with browser.new_context(
        viewport={"width": 390, "height": 900}, is_mobile=True, has_touch=True, service_workers="block"
    ) as context:
        page = context.new_page()
        writes = []

        def block_writes(route):
            if route.request.method not in {"GET", "HEAD", "OPTIONS"}:
                writes.append(route.request.method)
                route.abort()
            else:
                route.continue_()

        context.route("**/*", block_writes)
        assert page.goto(BASE_URL + "/client/demo.html").status == 200
        frame = page.frame_locator("#v")
        assets_nav = frame.locator('.fg:visible button[data-a="go"][data-v="assets"]')
        market_nav = frame.locator('.fg:visible button[data-a="go"][data-v="market"]')
        orders_nav = frame.locator('.fg:visible button[data-a="go"][data-v="orders"]')
        cash = frame.locator("#f-assets .grid3 .v").nth(1)
        holding = frame.locator('#f-assets .rw[data-a="sym"][data-v="NVDA"]')
        orders = frame.locator("#f-orders .od")

        assets_nav.click()
        starting_cash = cash.inner_text()
        starting_position = re.search(r"[\d,]+ 股 · 成本 [\d,.]+", holding.inner_text()).group()
        orders_nav.click()
        expect(orders.first).to_be_visible()
        starting_orders = orders.count()

        market_nav.click()
        frame.locator('#f-market .rw[data-a="sym"][data-v="NVDA"]').click()
        frame.locator('button[data-a="trade"][data-v="buy"]:visible').click()
        frame.locator('button[data-a="otype"][data-v="limit"]:visible').click()
        frame.locator("#in-q:visible").fill("2")
        frame.locator("#in-p:visible").fill("125")
        frame.locator('button[data-a="place"]:visible').click()
        confirm = frame.get_by_role("button", name="确认买入", exact=True)
        if use_touch:
            confirm.scroll_into_view_if_needed()
            bounds = confirm.bounding_box()
            x = bounds["x"] + bounds["width"] / 2
            y = bounds["y"] + bounds["height"] / 2
            page.touchscreen.tap(x, y)
            page.touchscreen.tap(x, y)
        else:
            confirm.dblclick()
        expect(orders).to_have_count(starting_orders + 1)
        expect(orders.first).to_contain_text("0 / 2 股")
        expect(orders.first.locator(".stt")).to_have_text("待成交")
        cancel = orders.first.locator('button[data-a="cancel"]')
        expect(cancel).to_be_visible()
        cancel.click()
        frame.get_by_role("button", name="确认撤单", exact=True).click()
        expect(orders.first.locator(".stt")).to_have_text("已撤销")
        expect(cancel).to_have_count(0)

        assets_nav.click()
        expect(cash).to_have_text(starting_cash)
        expect(holding).to_contain_text(starting_position, use_inner_text=True)
        assert not writes
