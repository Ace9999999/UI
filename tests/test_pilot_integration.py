"""Browser acceptance against the isolated Mercado Pilot API on 47327."""

import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from playwright.sync_api import expect


API = 'http://127.0.0.1:47327/api/pilot'
OPS = 'http://127.0.0.1:47327/api/ops'
FRONT = 'http://127.0.0.1:8081'
SESSION_KEY = 'trading.pilot.session.v1'
ROLE_KEY = 'trading.pilot.role.v1'
INVITE = os.getenv('PILOT_TEST_INVITE')
ARTIFACTS = os.getenv('PILOT_TEST_ARTIFACTS')
pytestmark = pytest.mark.skipif(not INVITE, reason='Requires the isolated Pilot fixture and its invite')


def allow_local(route):
    target = urlsplit(route.request.url)
    if target.hostname == '127.0.0.1' and target.port in (8081, 47327):
        route.continue_()
    else:
        route.abort()


def no_overflow(page, width):
    assert page.locator('html').evaluate('node => [node.clientWidth, node.scrollWidth]') == [width, width]


def record_screenshot(page, name):
    if ARTIFACTS:
        page.screenshot(path=str(Path(ARTIFACTS) / f'pilot-{name}.png'), full_page=True)


def check_workspace_layouts(page, name):
    original_viewport = page.viewport_size
    for width, height in ((1440, 810), (1920, 1080), (390, 844)):
        page.set_viewport_size({'width': width, 'height': height})
        no_overflow(page, width)
        header = page.locator('main > .pilot-header')
        expect(header).to_be_in_viewport(ratio=1)
        expect(header.get_by_role('img', name='Actinver')).to_have_css('width', '150px')
        expect(page.locator('main')).to_have_css('width', f'{1328 if width > 390 else 366}px')
        if name == 'client':
            assert page.locator('#pilot-chart').evaluate('''canvas => {
                const box = canvas.getBoundingClientRect();
                return canvas.width > 0 && Math.abs(box.height - box.width * canvas.height / canvas.width) < 1;
            }''')
        record_screenshot(page, f'{name}-{width}x{height}')
    page.set_viewport_size(original_viewport)


def register_account(page, width):
    login = f'pilot-ui-{uuid4().hex[:12]}@example.test'
    password = f'Local-Pilot-{uuid4().hex}'
    assert page.goto(FRONT + '/').status == 200
    page.get_by_role('link', name='打开登录页').click()
    expect(page.get_by_role('button', name='登录', exact=True)).to_be_enabled()
    expect(page.get_by_label('邮箱或登录 ID')).to_be_editable()
    expect(page.get_by_label('密码', exact=True)).to_be_editable()
    page.get_by_role('button', name='没有账户？立即注册').click()
    page.get_by_label('邮箱或登录 ID').fill(login)
    page.get_by_label('密码', exact=True).fill(password)
    page.get_by_label('确认密码').fill(password)
    page.get_by_label('邀请码').fill(INVITE)
    no_overflow(page, width)
    create = page.get_by_role('button', name='创建账户', exact=True)
    if width == 1440:
        expect(create).to_be_in_viewport(ratio=1)
    with page.expect_response(lambda r: r.url == API + '/register') as result:
        create.click()
    assert result.value.status == 201
    expect(page.locator('[data-profile]')).to_contain_text(login)
    return login, password


def register_and_login(page, width):
    login, password = register_account(page, width)
    with page.expect_response(lambda r: r.url == API + '/logout') as result:
        page.get_by_role('button', name='退出登录').click()
    assert result.value.status == 200
    expect(page.get_by_role('button', name='登录', exact=True)).to_be_enabled()
    page.get_by_label('邮箱或登录 ID').fill(login)
    page.get_by_label('密码', exact=True).fill(password)
    with page.expect_response(lambda r: r.url == API + '/markets') as result:
        with page.expect_response(lambda r: r.url == API + '/login') as sign_in:
            page.get_by_role('button', name='登录', exact=True).click()
    assert sign_in.value.status == 200
    expect(page).to_have_url(FRONT + '/client/')
    expect(page.locator('#pilot-profile')).to_contain_text(login)
    assert page.evaluate('key => sessionStorage.getItem(key)', ROLE_KEY) == 'customer'
    assert result.value.status == 200
    assert result.value.request.all_headers()['authorization'].startswith('Bearer ')
    assert result.value.json()['source'] == 'demo_replay'
    no_overflow(page, width)
    return result.value.json()['markets']


def register_and_open_workspace(page, width):
    register_account(page, width)
    page.get_by_role('button', name='打开前台').click()
    expect(page).to_have_url(FRONT + '/client/')
    expect(page.locator('#pilot-chart')).to_be_visible()


@pytest.mark.parametrize('width', [1440, 390])
def test_local_login_errors_token_logout_and_expiry(browser, width):
    with browser.new_context(viewport={'width': width, 'height': 810 if width == 1440 else 844}, is_mobile=width == 390,
                             has_touch=width == 390, service_workers='block') as context:
        context.route('**/*', allow_local)
        page = context.new_page()
        login, password = register_account(page, width)
        original = page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY)
        assert original
        page.get_by_role('button', name='退出登录').click()
        expect(page.get_by_role('button', name='登录', exact=True)).to_be_enabled()
        assert page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY) is None
        assert context.request.get(API + '/me', headers={'Authorization': f'Bearer {original}'}).status == 401

        page.goto(FRONT + '/login/')
        login_field = page.get_by_label('邮箱或登录 ID')
        password_field = page.get_by_label('密码', exact=True)
        submit = page.get_by_role('button', name='登录', exact=True)
        login_field.fill(login)
        password_field.fill('wrong')
        no_overflow(page, width)
        with page.expect_response(lambda r: r.url.endswith('/api/ops/login')) as denied:
            submit.click()
        assert denied.value.status == 401
        expect(page.get_by_role('alert')).to_have_text(denied.value.json()['detail'])
        expect(page.locator('#auth-session')).to_be_hidden()
        assert page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY) is None

        def disconnect(route):
            route.abort('connectionrefused')

        page.route(API + '/login', disconnect)
        password_field.fill(password)
        submit.click()
        expect(page.get_by_role('alert')).to_contain_text('本地服务未启动')
        expect(submit).to_be_enabled()
        expect(page.locator('#auth-session')).to_be_hidden()
        assert page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY) is None
        page.unroute(API + '/login', disconnect)

        with page.expect_response(lambda r: r.url == API + '/login') as signed_in:
            submit.click()
        assert signed_in.value.status == 200
        expect(page).to_have_url(FRONT + '/client/')
        expect(page.locator('#pilot-workspace')).to_be_visible()
        if width == 1440:
            page.goto(FRONT + '/admin/', wait_until='commit')
            expect(page).to_have_url(FRONT + '/client/')
            expect(page.locator('#pilot-workspace')).to_be_visible()
        expect(page.locator('#pilot-chart')).to_be_visible()
        expect(page.locator('#pilot-funding')).to_contain_text('暂无资金流水')
        expect(page.locator('#pilot-order-list')).to_contain_text('暂无订单')
        token = page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY)
        assert token and token != original
        headers = {'Authorization': f'Bearer {token}'}
        if width == 1440:
            page.evaluate('key => sessionStorage.setItem(key, "sub_account")', ROLE_KEY)
            with page.expect_response(OPS + '/sub-account/me') as forbidden:
                page.goto(FRONT + '/sub-account/')
            assert forbidden.value.status == 403
            expect(page.get_by_role('alert')).to_have_text(forbidden.value.json()['detail'])
            expect(page.locator('#workspace-data')).to_be_hidden()
            page.evaluate('key => sessionStorage.setItem(key, "customer")', ROLE_KEY)
            page.goto(FRONT + '/client/')
            page.get_by_role('button', name='持仓与资金').click()
            expect(page.get_by_role('button', name='刷新持仓和资金')).to_be_enabled()
        assert context.request.post(API + '/logout', headers=headers).status == 200
        expired_path = API + ('/portfolio?route=local' if width == 1440 else '/me')
        expired = context.request.get(expired_path, headers=headers)
        assert expired.status == 401
        with page.expect_response(lambda r: r.url == expired_path and r.status == 401):
            if width == 1440:
                page.get_by_role('button', name='刷新持仓和资金').click()
            else:
                page.reload(wait_until='commit')
        expect(page).to_have_url(FRONT + '/login/?reason=expired')
        expect(page.get_by_role('alert')).to_have_text(f"登录已失效，请重新登录。 {expired.json()['detail']}")
        expect(submit).to_be_enabled()
        assert page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY) is None
        no_overflow(page, width)
        record_screenshot(page, f'auth-expired-{width}')


def preview(page, side, quantity, limit=None):
    page.get_by_label('方向').select_option(side)
    page.get_by_label('类型').select_option('limit' if limit else 'market')
    page.get_by_label('数量').fill(str(quantity))
    if limit:
        page.get_by_label('限价', exact=True).fill(limit)
    if side == 'buy':
        with page.expect_response(lambda r: r.url == API + '/orders/quote') as result:
            page.get_by_role('button', name='预览委托').click()
        assert result.value.status == 200
        quoted = result.value.request.post_data_json
        assert UUID(quoted['id']).version == 4
        return quoted, result.value.json()
    page.get_by_role('button', name='预览委托').click()
    return None, None


def submit(page):
    with page.expect_response(lambda r: r.url == API + '/orders') as result:
        page.get_by_role('button', name='提交委托').click()
    assert result.value.status == 200
    payload = result.value.request.post_data_json
    assert UUID(payload['id']).version == 4 and payload['route'] == 'local'
    return payload, result.value.json()


@pytest.mark.parametrize(('width', 'market', 'symbol', 'currency'), [
    (1440, 'US', 'AAPL', 'USD'), (390, 'MX', 'AMXB', 'MXN'), (390, 'RO', 'TLV', 'RON'),
])
def test_pilot_register_trade_cancel_and_funding(browser, width, market, symbol, currency):
    with browser.new_context(viewport={'width': width, 'height': 900}, is_mobile=width == 390,
                             has_touch=width == 390, service_workers='block') as context:
        context.route('**/*', allow_local)
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        groups = register_and_login(page, width)
        assert {group['code'] for group in groups} == {'US', 'MX', 'RO'}
        quote = next(asset for group in groups if group['code'] == market
                     for asset in group['assets'] if asset['symbol'] == symbol)
        page.locator('#pilot-market').select_option(market)
        page.get_by_text('行情列表', exact=True).click()
        market_rows = page.locator('#pilot-market-list button')
        group = next(item for item in groups if item['code'] == market)
        expect(market_rows).to_have_count(len(group['assets']))
        selected = page.locator(f'#pilot-market-list button[data-symbol="{symbol}"]')
        expect(selected).to_contain_text(currency)
        selected.click()
        expect(selected).to_have_attribute('aria-pressed', 'true')
        expect(page.get_by_label('标的')).to_have_value(symbol)
        with page.expect_response(lambda r: r.url == API + f'/chart/{market}/{symbol}?interval=1D') as chart_result:
            page.get_by_label('周期').select_option('1D')
        candles = chart_result.value.json()
        assert candles['source'] == 'demo_replay' and candles['candles']
        expect(page.locator('#pilot-chart')).to_be_visible()
        expect(page.locator('#pilot-chart-status')).to_contain_text(symbol)
        assert page.locator('#pilot-chart').evaluate('canvas => canvas.getContext("2d").getImageData(0,0,canvas.width,canvas.height).data.some(Boolean)')
        if market == 'US':
            check_workspace_layouts(page, 'client')
        record_screenshot(page, f'{market}-{width}-trade')

        trade_tab = page.get_by_role('button', name='行情与下单')
        order_tab = page.get_by_role('button', name='订单', exact=True)
        account_tab = page.get_by_role('button', name='持仓与资金')
        account_tab.click()
        wallet = page.locator(f'#pilot-wallets [data-currency="{currency}"]')
        position = page.locator(f'#pilot-positions [data-market="{market}"][data-symbol="{symbol}"]')
        expect(wallet).to_be_visible()
        starting_cash = int(wallet.get_attribute('data-cash'))
        expect(position).to_have_count(0)
        no_overflow(page, width)

        trade_tab.click()
        quoted, buy_quote = preview(page, 'buy', 3)
        bought_body, bought = submit(page)
        assert bought_body == quoted | {'funding_quote_id': buy_quote['quote_id']}
        assert (bought['status'], bought['filled_qty'], bought['fill_price']) == ('filled', 3, quote['ask'])
        account_tab.click()
        cash_after_buy = starting_cash - 3 * quote['ask']
        expect(wallet).to_have_attribute('data-cash', str(cash_after_buy))
        expect(position).to_have_attribute('data-quantity', '3')

        trade_tab.click()
        preview(page, 'sell', 1)
        sold_body, sold = submit(page)
        assert sold_body['side'] == 'sell' and 'funding_quote_id' not in sold_body
        assert (sold['status'], sold['filled_qty'], sold['fill_price']) == ('filled', 1, quote['bid'])
        account_tab.click()
        cash_after_sell = cash_after_buy + quote['bid']
        expect(wallet).to_have_attribute('data-cash', str(cash_after_sell))
        expect(position).to_have_attribute('data-quantity', '2')

        trade_tab.click()
        preview(page, 'buy', 2, '0.01')
        pending_body, pending = submit(page)
        assert pending_body['limit_price'] == 1 and pending['status'] == 'pending'
        account_tab.click()
        expect(wallet).to_have_attribute('data-available', str(cash_after_sell - 2))
        order_tab.click()
        row = page.locator(f'#pilot-order-list [data-order-id="{pending["id"]}"]')
        if market == 'US':
            detail_path = API + f'/orders/{pending["id"]}'
            missing_path = API + f'/orders/{uuid4()}'

            def fetch_missing_order(route):
                route.fulfill(response=route.fetch(url=missing_path))

            page.route(detail_path, fetch_missing_order)
            with page.expect_response(detail_path) as missing:
                row.get_by_role('button', name='查看详情').click()
            assert missing.value.status == 404
            expect(page.locator('#pilot-history-status')).to_have_text(missing.value.json()['detail'])
            expect(page.locator('#pilot-order-detail')).to_be_hidden()
            page.unroute(detail_path, fetch_missing_order)
        with page.expect_response(lambda r: r.url == API + f'/orders/{pending["id"]}') as detail:
            row.get_by_role('button', name='查看详情').click()
        assert detail.value.status == 200 and detail.value.json()['status'] == 'pending'
        with page.expect_response(lambda r: r.url == API + f'/orders/{pending["id"]}/cancel') as cancel:
            page.get_by_role('button', name='撤销委托').click()
        assert cancel.value.status == 200 and cancel.value.json()['status'] == 'cancelled'
        expect(row).to_have_attribute('data-status', 'cancelled')
        expect(page.locator('#pilot-order-detail')).to_contain_text('已撤单')
        no_overflow(page, width)
        record_screenshot(page, f'{market}-{width}-orders')

        account_tab.click()
        expect(wallet).to_have_attribute('data-available', str(cash_after_sell))
        expect(position).to_have_attribute('data-quantity', '2')
        with page.expect_response(lambda response: response.url == API + '/portfolio?route=local') as portfolio:
            page.get_by_role('button', name='刷新持仓和资金').click()
        assert portfolio.value.status == 200
        snapshot = portfolio.value.json()
        expect(page.locator('#pilot-equity')).to_have_attribute('data-amount', str(snapshot['equity']))
        expect(page.locator('#pilot-pnl')).to_have_attribute('data-currency', snapshot['display_currency'])
        expect(page.locator('#pilot-pnl')).to_have_attribute('data-amount', str(snapshot['pnl']))
        holding = next(item for item in snapshot['positions'] if item['market'] == market and item['symbol'] == symbol)
        assert holding['pnl'] != 0
        expect(position.locator('[data-amount]')).to_have_attribute('data-amount', str(holding['pnl']))
        expect(position.locator('[data-amount]')).to_have_attribute('data-currency', currency)
        ledger = page.locator('#pilot-funding')
        expect(ledger.locator(f'[data-reference="{bought["id"]}"][data-event="fill"]')).to_have_attribute('data-cash-delta', str(-3 * quote['ask']))
        expect(ledger.locator(f'[data-reference="{sold["id"]}"][data-event="sell"]')).to_have_attribute('data-cash-delta', str(quote['bid']))
        for event, hold in [('freeze', '2'), ('cancel', '-2')]:
            expect(ledger.locator(f'[data-reference="{pending["id"]}"][data-event="{event}"]')).to_have_attribute('data-hold-delta', hold)
        record_screenshot(page, f'{market}-{width}-account')
        no_overflow(page, width)
        assert not errors

        trade_tab.click()
        preview(page, 'sell', 10000)
        with page.expect_response(lambda r: r.url == API + '/orders') as failure:
            page.get_by_role('button', name='提交委托').click()
        assert failure.value.status == 409
        expect(page.locator('#pilot-order-status')).to_have_text(failure.value.json()['detail'])
        expect(page.get_by_role('button', name='重试同一委托')).to_be_hidden()


def test_pilot_retries_same_order_uuid_after_lost_response_and_keeps_offline_separate(browser):
    with browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block') as context:
        context.route('**/*', allow_local)
        page = context.new_page()
        register_and_open_workspace(page, 1440)
        requests = []
        snapshots = []

        def lose_first_response(route):
            requests.append(route.request.post_data_json)
            response = route.fetch()
            snapshots.append(response.json())
            if len(requests) == 1:
                route.abort('failed')
            else:
                route.fulfill(response=response)

        page.route(API + '/orders', lose_first_response)
        page.locator('#pilot-market').select_option('US')
        page.get_by_label('标的').select_option('AAPL')
        preview(page, 'buy', 2)
        page.get_by_role('button', name='提交委托').click()
        expect(page.locator('#pilot-order-status')).to_contain_text('委托结果未确认')
        expect(page.locator('#pilot-order-status')).not_to_contain_text('已成交')
        page.reload()
        expect(page.get_by_role('button', name='重试同一委托')).to_be_enabled()
        page.get_by_role('button', name='重试同一委托').click()
        expect(page.locator('#pilot-order-status')).to_contain_text('已成交')
        assert len(requests) == 2 and requests[0] == requests[1]
        assert UUID(requests[0]['id']).version == 4 and snapshots[0] == snapshots[1]
        page.unroute(API + '/orders', lose_first_response)
        conflict = page.evaluate("""async body => {
            try { await window.PilotPreview.request('/orders', {method: 'POST', body}); }
            catch (error) { return {status: error.status, detail: error.message}; }
        }""", requests[0] | {'quantity': 3})
        assert conflict == {'status': 409, 'detail': 'order_conflict'}
        page.get_by_role('button', name='持仓与资金').click()
        expect(page.locator('#pilot-positions [data-symbol="AAPL"]')).to_have_attribute('data-quantity', '2')
        expect(page.locator(f'#pilot-funding [data-reference="{requests[0]["id"]}"][data-event="fill"]')).to_have_count(1)

        page.route(API + '/**', lambda route: route.abort('connectionrefused'))
        page.reload()
        expect(page.locator('#pilot-status')).to_contain_text('本地模拟 API 无法连接')
        expect(page.locator('#pilot-workspace')).to_be_hidden()
        page.get_by_role('link', name='离线演示').click()
        expect(page.locator('iframe#v')).to_be_visible()
        assert page.evaluate("() => typeof window.__tradeApi") == 'undefined'


def test_pilot_keeps_reference_chart_separate_and_surfaces_account_outage(browser):
    with browser.new_context(viewport={'width': 390, 'height': 900}, is_mobile=True, has_touch=True) as context:
        context.route('**/*', allow_local)
        page = context.new_page()
        register_and_open_workspace(page, 390)
        expect(page.locator('#pilot-chart')).to_be_visible()
        widget_loader = 'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js'
        expect(page.locator(f'#pilot-reference-chart script[src="{widget_loader}"]')).to_have_count(0)
        with page.expect_request(widget_loader):
            page.get_by_text('TradingView 参考图', exact=True).click()
        expect(page.locator('#pilot-reference-chart')).to_contain_text('TradingView 免费图表加载失败')
        expect(page.locator('#pilot-chart')).to_be_visible()
        no_overflow(page, 390)

        page.get_by_role('button', name='持仓与资金').click()
        expect(page.locator('#pilot-equity')).not_to_have_text('—')
        page.route(API + '/portfolio?*', lambda route: route.abort('connectionrefused'))
        page.route(API + '/funding/transactions', lambda route: route.abort('connectionrefused'))
        page.get_by_role('button', name='刷新持仓和资金').click()
        expect(page.locator('#pilot-account-status')).to_contain_text('本地模拟 API 无法连接')
        expect(page.locator('#pilot-funding')).to_contain_text('当前资金流水不可用')
        expect(page.locator('#pilot-wallets')).to_contain_text('当前余额不可用')
        expect(page.locator('#pilot-equity')).to_have_text('—')
        expect(page.locator('#pilot-pnl')).to_have_text('—')


def test_pilot_restores_only_a_confirmed_session_and_revokes_it_on_logout(browser):
    with browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block') as context:
        context.route('**/*', allow_local)
        page = context.new_page()
        register_and_open_workspace(page, 1440)
        me = API + '/me'
        login = FRONT + '/login/?mode=pilot'

        def disconnect(route):
            route.abort('connectionrefused')

        page.route(me, disconnect)
        page.goto(login)
        expect(page.locator('#auth-feedback')).to_contain_text('会话恢复失败')
        expect(page.locator('#auth-session')).to_be_hidden()
        expect(page.get_by_role('button', name='登录', exact=True)).to_be_enabled()
        page.unroute(me, disconnect)

        with page.expect_response(lambda res: res.url == me and res.request.method == 'GET') as current:
            page.reload()
        assert current.value.status == 200
        credentials = current.value.request.all_headers()['authorization']
        expect(page.locator('#auth-session')).to_be_visible()
        expect(page.locator('#auth-feedback')).to_contain_text('登录状态已恢复')
        page.get_by_role('button', name='打开前台').click()
        with page.expect_response(lambda res: res.url == API + '/logout') as logout:
            page.get_by_role('button', name='退出登录').click()
        assert logout.value.status == 200
        expect(page.locator('#pilot-workspace')).to_be_hidden()
        expect(page.get_by_role('link', name='登录或注册')).to_be_visible()
        assert context.request.get(me, headers={'Authorization': credentials}).status == 401


@pytest.mark.parametrize(('width', 'role'), [(1440, 'operator_admin'), (390, 'operator')])
def test_unified_login_enters_real_local_operations_workspace(browser, width, role):
    prefix = 'PILOT_TEST_ADMIN' if role == 'operator_admin' else 'PILOT_TEST_OPERATOR'
    login, password = os.getenv(prefix + '_LOGIN'), os.getenv(prefix + '_PASSWORD')
    if not login or not password:
        pytest.skip(f'Isolated {role} fixture credentials are required')
    with browser.new_context(viewport={'width': width, 'height': 810 if width == 1440 else 844}, is_mobile=width == 390,
                             has_touch=width == 390, service_workers='block', reduced_motion='reduce') as context:
        context.route('**/*', allow_local)
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(FRONT + '/admin/', wait_until='commit')
        expect(page).to_have_url(FRONT + '/login/')
        page.get_by_label('邮箱或登录 ID').fill(login)
        page.get_by_label('密码', exact=True).fill(password)
        with page.expect_response(lambda r: r.url == OPS + '/login') as authenticated:
            page.get_by_role('button', name='登录', exact=True).click()
        assert authenticated.value.status == 200
        expect(page).to_have_url(FRONT + '/admin/')
        assert page.evaluate('key => sessionStorage.getItem(key)', ROLE_KEY) == role
        token = page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY)
        identity = context.request.get(OPS + '/me', headers={'Authorization': f'Bearer {token}'}).json()
        assert identity['account_role'] == role and identity['workspace_path'] == '/admin/'
        expect(page.get_by_role('heading', name='总账户与运营')).to_be_visible()
        expect(page.locator('#workspace-status')).to_contain_text('运营管理员' if role == 'operator_admin' else '运营账号')
        expect(page.get_by_role('heading', name='最近订单')).to_be_visible()
        page.get_by_role('button', name='客户', exact=True).click()
        page.get_by_label('搜索账户').fill('other-scope-child@example.test')
        expect(page.get_by_role('region', name='客户').get_by_text('other-scope-child@example.test', exact=True)).to_be_visible()
        page.get_by_label('搜索账户').fill('nonexistent-local-user')
        expect(page.get_by_text('没有匹配的账户')).to_be_visible()
        no_overflow(page, width)
        page.get_by_role('button', name='总览', exact=True).click()
        if role == 'operator_admin':
            check_workspace_layouts(page, 'admin')
        record_screenshot(page, f'investment-admin-{width}')
        page.goto(FRONT + '/sub-account/', wait_until='commit')
        expect(page).to_have_url(FRONT + '/admin/')
        expect(page.locator('#workspace-data')).to_be_visible()
        assert context.request.get(API + '/me', headers={'Authorization': f'Bearer {token}'}).status == 401
        with page.expect_response(lambda r: r.url == OPS + '/logout') as logged_out:
            page.get_by_role('button', name='退出登录').click()
        assert logged_out.value.status == 200
        expect(page).to_have_url(FRONT + '/login/')
        assert page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY) is None
        assert errors == []


@pytest.mark.parametrize(('role', 'path'), [('sub_account', '/sub-account/'), ('master_account', '/admin/')])
def test_real_group_workspace_scopes_and_wrong_route(browser, role, path):
    password = os.getenv('PILOT_TEST_GROUP_PASSWORD')
    if not password:
        pytest.skip('Isolated group fixture credentials are required')
    is_sub = role == 'sub_account'
    login = f'scope-{"child" if is_sub else "master"}@example.test'
    with browser.new_context(viewport={'width': 1440, 'height': 810}, service_workers='block',
                             reduced_motion='reduce') as context:
        context.route('**/*', allow_local)
        page = context.new_page()
        responses = {}
        errors = []
        page.on('response', lambda response: responses.update({urlsplit(response.url).path: response}))
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(FRONT + '/login/')
        page.get_by_label('邮箱或登录 ID').fill(login)
        page.get_by_label('密码', exact=True).fill(password)
        with page.expect_response(API + '/login') as signed_in:
            page.get_by_role('button', name='登录', exact=True).click()
        assert signed_in.value.status == 200
        expect(page).to_have_url(FRONT + path)
        expect(page.locator('#workspace-data')).to_be_visible()
        assert page.evaluate('key => sessionStorage.getItem(key)', ROLE_KEY) == role
        token = page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY)
        headers = {'Authorization': f'Bearer {token}'}
        identity = context.request.get(API + '/me', headers=headers).json()
        assert identity['account_role'] == role and identity['workspace_path'] == path
        label = '本账户' if is_sub else '直属子账户'
        expect(page.get_by_role('region', name=label).get_by_text('scope-child@example.test', exact=True).first).to_be_visible()
        expect(page.locator('#workspace-data')).not_to_contain_text('other-scope-child@example.test')
        if is_sub:
            profile = responses['/api/ops/sub-account/me']
            dashboard = responses['/api/ops/sub-account/dashboard']
            assert profile.status == dashboard.status == 200
            assert profile.json()['account_role'] == 'sub_account'
            assert [row['id'] for row in dashboard.json()['accounts']] == [profile.json()['id']]
            assert context.request.get(OPS + '/dashboard', headers=headers).status == 403
            assert context.request.get(API + '/master/subaccounts', headers=headers).status == 403
            assert '/api/ops/dashboard' not in responses
        else:
            dashboard = responses['/api/ops/dashboard']
            assert dashboard.status == 200
            assert [row['login'] for row in dashboard.json()['customers']] == ['scope-child@example.test']
            assert context.request.get(OPS + '/sub-account/dashboard', headers=headers).status == 403
            assert context.request.get(API + '/master/subaccounts/999999', headers=headers).status == 404
        check_workspace_layouts(page, role)
        for wrong_path in ('/client/', '/admin/' if is_sub else '/sub-account/'):
            page.goto(FRONT + wrong_path, wait_until='commit')
            expect(page).to_have_url(FRONT + path)
            expect(page.locator('#workspace-data')).to_be_visible()
        with page.expect_response(API + '/logout') as revoked:
            page.get_by_role('button', name='退出登录').click()
        assert revoked.value.status == 200
        expect(page).to_have_url(FRONT + '/login/')
        assert context.request.get(API + '/me', headers=headers).status == 401
        assert errors == []


def test_unrecognized_account_role_refuses_workspace_access(browser):
    with browser.new_context(service_workers='block') as context:
        context.route('**/*', allow_local)
        page = context.new_page()
        register_account(page, 1280)
        token = page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY)
        response = context.request.get(API + '/me', headers={'Authorization': f'Bearer {token}'})
        assert response.status == 200
        message = page.evaluate('''profile => {
            try { window.PilotPreview.validateIdentity({...profile, account_role: 'unexpected-role'}); }
            catch (error) { return error.message; }
        }''', response.json())
        assert message == '后端返回了未配置的账户角色。'
        page.evaluate('key => sessionStorage.setItem(key, "unexpected-role")', ROLE_KEY)
        page.goto(FRONT + '/admin/')
        expect(page.get_by_role('alert')).to_contain_text('账户角色无法识别')
        expect(page.locator('#workspace-data')).to_be_hidden()
        assert page.evaluate('key => sessionStorage.getItem(key)', SESSION_KEY) is None
