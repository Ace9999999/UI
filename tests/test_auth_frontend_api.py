"""登录页对真实 Spring Boot 认证 API 的端到端回归。

运行前启动后端并保持静态预览服务在 FRONT_BASE_URL（默认 8081）。
测试账号为随机生成的本地临时账号，不使用真实凭据或资金接口。
"""

import os
import uuid

from playwright.sync_api import Page, expect

BASE_URL = os.getenv("FRONT_BASE_URL", "http://127.0.0.1:8081")
LOGIN_URL = f"{BASE_URL.rstrip('/')}/login/index.html?mode=legacy"
PASSWORD = "Local-Test-Password-2026!"


def test_register_login_refresh_and_logout_with_live_api(page: Page):
    login_id = f"ui-{uuid.uuid4().hex[:12]}@example.test"
    page.goto(LOGIN_URL, wait_until="networkidle")

    # Register and confirm the backend returns a usable session/profile.
    page.get_by_role("button", name="没有账户？立即注册").click()
    page.get_by_label("邮箱或登录 ID").fill(login_id)
    page.get_by_label("密码", exact=True).fill(PASSWORD)
    page.get_by_label("确认密码").fill(PASSWORD)
    page.get_by_role("button", name="创建账户", exact=True).click()
    expect(page.locator("#auth-session")).to_be_visible(timeout=15000)
    expect(page.locator("[data-profile]")).to_contain_text(login_id)
    expect(page.locator("#auth-feedback")).to_contain_text("认证成功")

    # Explicit refresh must rotate the token pair while preserving authenticated access.
    old_pair = page.evaluate("""() => {
      const s = JSON.parse(sessionStorage.getItem('trading.auth.session.v1'));
      return { accessToken: s.accessToken, refreshToken: s.refreshToken };
    }""")
    page.get_by_role("button", name="立即刷新 Token").click()
    expect(page.locator("#auth-feedback")).to_contain_text("Token 已刷新", timeout=15000)
    new_pair = page.evaluate("""() => {
      const s = JSON.parse(sessionStorage.getItem('trading.auth.session.v1'));
      return { accessToken: s.accessToken, refreshToken: s.refreshToken };
    }""")
    assert new_pair["accessToken"] != old_pair["accessToken"]
    assert new_pair["refreshToken"] != old_pair["refreshToken"]
    expect(page.locator("[data-profile]")).to_contain_text(login_id)

    # Logout, then log in with the same credentials through the actual login endpoint.
    page.get_by_role("button", name="退出登录").click()
    expect(page.locator("#auth-form")).to_be_visible()
    expect(page.locator("#auth-session")).to_be_hidden()
    page.get_by_label("邮箱或登录 ID").fill(login_id)
    page.get_by_label("密码", exact=True).fill(PASSWORD)
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page.locator("#auth-session")).to_be_visible(timeout=15000)
    expect(page.locator("[data-profile]")).to_contain_text(login_id)
    expect(page.locator("#auth-feedback")).to_contain_text("认证成功")
