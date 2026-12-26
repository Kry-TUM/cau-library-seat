from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / ".deps"))
from playwright.sync_api import Error, TimeoutError, sync_playwright

from credentials import load_login

SCHOOL_LOGIN_ORIGIN = "https://onecas.cau.edu.cn"
LOGIN_VERIFICATION = re.compile(
    r"安全验证|二次验证|二步验证|多因素|身份核验|请.*(验证码|滑块|扫码)|短信验证|动态口令"
)
LOGIN_LOCKED = re.compile(r"(?:账号|帐号|账户|用户).{0,12}(?:已被锁定|已锁定|被冻结|已冻结)|尝试次数过多")
LOGIN_REJECTED = re.compile(r"(?:密码|用户名|账号|帐号|账户|口令)\s*(?:输入)?(?:错误|不正确|不匹配|有误|无效|不存在)")


class LoginError(Exception):
    pass


class TemporaryLoginError(LoginError):
    """A fresh visit to the reservation page may restore the session."""


def reservation_url():
    try:
        url = (ROOT / "library-url.txt").read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        raise LoginError("请先按 README 在 library-url.txt 中填写预约首页链接。") from None
    prefix = "https://lib.cau.edu.cn/reserve/front/third/apps/seatengine/index"
    if not (url == prefix or url.startswith(prefix + "?")) or any(c.isspace() for c in url):
        raise LoginError("请检查 library-url.txt 中的图书馆 HTTPS 预约首页链接。")
    return url


def on_site(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc == "lib.cau.edu.cn" and parts.path.startswith("/reserve/")


def on_login(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and (
        (parts.hostname == "onecas.cau.edu.cn" and parts.path.rstrip("/") == "/tpass/login")
        or (parts.hostname == "lib.cau.edu.cn" and parts.path.startswith("/thesis/cas/"))
    )


def on_school_form(url):
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.netloc == "onecas.cau.edu.cn"
            and parts.path.rstrip("/") == "/tpass/login")


def check_login_verification(page):
    if (page.locator('input[autocomplete="one-time-code"]:visible, iframe[title*="验证"]:visible, '
                     'input[placeholder*="验证码"]:visible, .geetest_panel:visible').count()
            or page.get_by_text(LOGIN_VERIFICATION).filter(visible=True).count()):
        raise LoginError("学校要求验证码或二次验证，请使用「登录 / 续期」完成验证。")
    if on_school_form(page.url):
        if page.get_by_text(LOGIN_LOCKED).filter(visible=True).count():
            raise LoginError("学校登录页提示账号受限或尝试次数过多，请暂停尝试并查看学校提示。")
        if page.get_by_text(LOGIN_REJECTED).filter(visible=True).count():
            raise LoginError("学校登录页提示账号或密码有误。请检查登录设置。")


def automatic_login(page):
    """Submit the official account form once, then check for the reservation page."""
    if not on_school_form(page.url):
        return False
    try:
        login = load_login()
    except (OSError, ValueError) as exc:
        raise LoginError("无法读取本机登录设置，请重新设置「自动登录」。") from exc
    if login is None:
        return False
    try:
        check_login_verification(page)
        form = page.locator("form#loginForm:visible")
        form.wait_for(timeout=5000)
        account = form.locator("input#un:visible")
        password = form.locator("input#pd[type=password]:visible")
        submit = form.locator("#index_login_btn:visible").filter(has_text=re.compile(r"^\s*登录\s*$"))
        # The current page and the browser-resolved form destination must both be official.
        action_origin = form.evaluate("el => new URL(el.action).origin")
        if not on_school_form(page.url) or action_origin != SCHOOL_LOGIN_ORIGIN:
            raise LoginError("学校登录表单的地址已变化，请使用「登录 / 续期」。")
        check_login_verification(page)
        account.fill(login[0], timeout=5000)
        password.fill(login[1], timeout=5000)
        password.blur(timeout=3000)
        check_login_verification(page)
        if (not on_school_form(page.url)
                or form.evaluate("el => new URL(el.action).origin") != SCHOOL_LOGIN_ORIGIN):
            raise LoginError("填写后登录页地址已变化，未提交。请使用「登录 / 续期」。")
        if account.input_value(timeout=3000) != login[0] or password.input_value(timeout=3000) != login[1]:
            raise LoginError("登录框中的内容与本机保存的信息不一致，未提交。请使用「登录 / 续期」。")
        submit.click(timeout=5000)
        for _ in range(30):
            if on_site(page.url):
                return True
            check_login_verification(page)
            if on_school_form(page.url) and page.get_by_text("登录失败").filter(visible=True).count():
                raise TemporaryLoginError("学校页面提示登录失败，原因未确定。")
            page.wait_for_timeout(500)
    except Error:
        # Playwright input errors can include the value being filled.
        raise TemporaryLoginError("学校登录页加载或操作中断。") from None
    raise TemporaryLoginError("自动登录后未进入预约页。")


def launch(pw, headless=False, profile=None):
    return pw.chromium.launch_persistent_context(
        str(profile or ROOT / ".profile"), channel="msedge", headless=headless,
        locale="zh-CN", timezone_id="Asia/Shanghai", viewport={"width": 1280, "height": 850},
        accept_downloads=False,
    )


def entry(context, *, timeout=45000):
    page = context.pages[0] if context.pages else context.new_page()
    response = page.goto(reservation_url(), wait_until="domcontentloaded", timeout=timeout)
    if response is not None and response.status >= 400:
        raise Error(f"HTTP {response.status}")
    return page


def test_login():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        try:
            context = browser.new_context(locale="zh-CN", timezone_id="Asia/Shanghai")
            page = entry(context)
            if not automatic_login(page):
                raise LoginError("无法测试，请保存自动登录设置并检查学校登录页。")
            page.locator(".sind_top_btn").filter(has_text="预约座位").wait_for(timeout=12000)
        finally:
            browser.close()
    return "自动登录测试通过，已进入预约首页。"


if __name__ == "__main__":
    if sys.argv[1:] == ["--test-login"]:
        try:
            print(test_login())
        except LoginError as exc:
            print(str(exc))
            sys.exit(1)
        except Error:
            print("自动登录测试无法打开预约页，请检查网络或学校登录页。")
            sys.exit(1)
        sys.exit(0)
    with sync_playwright() as pw:
        context = launch(pw)
        try:
            page = entry(context)
            if sys.stdout:
                print("请在 Edge 中完成登录，完成后可关闭窗口。", flush=True)
            for _ in range(600):
                if not context.pages:
                    break
                page = context.pages[-1]
                if on_site(page.url) and page.locator(".sind_top_btn").filter(has_text="预约座位").count():
                    page.wait_for_timeout(1200)
                    break
                page.wait_for_timeout(1000)
            else:
                sys.exit(1)
            if not context.pages:
                sys.exit(1)
        except Error:
            sys.exit(1)
        finally:
            context.close()
