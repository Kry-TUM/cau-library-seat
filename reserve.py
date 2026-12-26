"""中农图书馆自助阅览室。只有 --scheduled 可以提交。"""
import ctypes
import re
import sys
import time
from contextlib import contextmanager
from datetime import timedelta
from urllib.parse import urlsplit

from browser import (Error, LoginError, TemporaryLoginError, TimeoutError, automatic_login,
                     check_login_verification, entry, launch, on_login, on_site, sync_playwright)
from plan import ROOM, ROOT, choose, clock, for_day, log, minutes, now, period, read

BASE = "/reserve/front/third/apps/seatengine/"
CHALLENGE = ".number_validator_pop:visible, #cxCaptcha iframe:visible, .geetest_panel:visible"


class Stop(Exception):
    pass


class RetryablePage(Stop):
    """提交前可通过重新加载页面恢复的故障。"""


class UnexpectedPage(RetryablePage):
    """导航完成，但页面与预约流程不匹配。"""


@contextmanager
def keep_awake(scheduled):
    """只在定时任务运行期间阻止空闲睡眠，完成后由 Windows 判断是否仍无人使用。"""
    if not scheduled or sys.platform != "win32":
        yield
        return
    continuous, system_required = 0x80000000, 0x00000001
    change = ctypes.windll.kernel32.SetThreadExecutionState
    change.argtypes = [ctypes.c_uint32]
    change.restype = ctypes.c_uint32
    previous = change(continuous | system_required)
    if not previous:
        log("未能临时阻止空闲睡眠，继续尝试预约。")
    try:
        yield
    finally:
        if previous and not change(continuous | previous):
            log("还原睡眠状态失败，进程退出后将释放请求。")


def failure_code(exc):
    # 浏览器原始报错可能带登录参数，只记录错误代码。
    match = re.search(r"\b(?:ERR_[A-Z0-9_]+|HTTP [45]\d\d)\b", str(exc))
    if match:
        return match.group()
    if isinstance(exc, TimeoutError):
        return "加载超时"
    if "has been closed" in str(exc):
        return "浏览器已关闭"
    return "页面加载中断"


def retryable(code):
    if code.startswith("HTTP "):
        return code in {"HTTP 408", "HTTP 500", "HTTP 502", "HTTP 503", "HTTP 504"}
    return not code.startswith(("ERR_CERT_", "浏览器已关闭", "ERR_BLOCKED_", "ERR_TOO_MANY_REDIRECTS"))


def prepare_order(context, live, release, deadline, plan, start, end):
    day = release.date().isoformat()
    attempt = 0
    while True:
        started = now()
        if live and started < release:
            raise Stop("未到 07:01，不访问预约网站。")
        if live and started >= deadline:
            raise Stop("已到 07:05，停止重试。")
        attempt += 1
        if live:
            log(f"第 {attempt} 轮，打开预约首页并检查登录状态。")
        page = None
        phase = "打开预约首页"
        try:
            remaining_ms = int((deadline - started).total_seconds() * 1000)
            timeout = max(1, min(20000, remaining_ms)) if live else 45000
            page = entry(context, timeout=timeout)
            phase = "自动登录"
            if automatic_login(page):
                log("已通过学校统一登录恢复预约会话。")
            phase = "检查预约首页"
            book = home(page, day, live)
            if live:
                log("已进入预约首页。")
                if now() >= deadline:
                    raise Stop("已到 07:05，停止选座。")
            phase = "进入自助阅览室"
            open_room(page, book, day)
            phase = "选择时段"
            pick_time(page, day, start, end)
            phase = "选择座位"
            number = pick_seat(page, plan)
            phase = "核对预约信息"
            submit = check_order(page, day, start, end, number)
            return page, number, submit
        except (Error, RetryablePage, TemporaryLoginError) as exc:
            if isinstance(exc, Error) and page and not page.is_closed():
                try:
                    check_interruption(page)
                except (RetryablePage, Error) as interruption:
                    exc = interruption
            code = failure_code(exc) if isinstance(exc, Error) else str(exc).rstrip("。")
            message = f"{phase}失败（{code}）"
            if not live or not retryable(code):
                raise Stop(message + "。") from None
            # 按两次尝试的开始时间计时，扣除已经花在加载页面上的时间。
            next_try = max(started + timedelta(minutes=1), now())
            if next_try >= deadline:
                raise Stop(message + "，下次重试将超出 07:05 截止时间。") from None
            log(f"{message}，将于 {next_try:%H:%M:%S} 重试。")
            time.sleep(max(0, (next_try - now()).total_seconds()))


def compact(text):
    return re.sub(r"\s+", "", text)


def check_interruption(page):
    if on_login(page.url):
        check_login_verification(page)
        raise RetryablePage("学校网站要求重新登录，请检查登录设置")
    if (page.locator(CHALLENGE).count() or
            page.get_by_text(re.compile("请完成安全验证|请.*滑块|请输入.*验证码")).first.is_visible()):
        raise Stop("网页要求人工验证，请自行打开预约页处理。")


def verify(page, route):
    check_interruption(page)
    if not on_site(page.url) or urlsplit(page.url).path != BASE + route:
        if not on_site(page.url):
            raise UnexpectedPage("跳转到预约系统以外的页面，请检查网络是否需要认证")
        raise UnexpectedPage("预约系统未显示预期页面")


def home(page, day, live):
    page.set_default_timeout(12000)
    verify(page, "index")
    book = page.locator(".sind_top_btn").filter(has_text="预约座位")
    book.wait_for()
    # 首页的升级通知可能在首屏加载后才出现。
    page.wait_for_timeout(900)
    notice = page.locator(".reminder_pop:visible .rp_sure").filter(has_text="开始预约")
    if notice.count() == 1:
        notice.click()
    if live and any(day in item for item in page.locator(".s_now:visible").all_inner_texts()):
        raise Stop("首页已有当天预约，跳过。")
    return book


def open_room(page, book, day):
    book.click()
    page.locator(".scr_list").first.wait_for()
    verify(page, "list")
    if page.locator("li.active .mtab_time").inner_text().strip() != day[5:]:
        raise Stop("当前日期不是今天。")
    room = page.locator(".scr_list").filter(
        has=page.locator(".scr_title").filter(has_text=re.compile(r"^\s*东馆\s*-一层\s*-自助阅览室\s*$")))
    room.locator(".scr_sch").click()
    page.locator(".order_top .o_time").filter(has_text=day).wait_for()
    page.locator(".o_title").filter(has_text="自助阅览室").wait_for()
    page.locator(".time_cell").first.wait_for(state="attached")
    check_room(page, day)


def check_room(page, day):
    verify(page, "select")
    if compact(page.locator(".o_title").inner_text()) != ROOM or not compact(
            page.locator(".o_time").inner_text()).startswith(day):
        raise Stop("阅览室或预约日期不匹配。")


def pick_time(page, day, start, end):
    panel = page.locator(".time_pop")
    if not panel.is_visible():
        page.locator(".o_use").click()
    panel.wait_for()
    if day not in panel.locator(".time_top").inner_text():
        raise Stop("时间选择器日期不匹配。")
    slots = [clock(t) + "-" + clock(t + 30) for t in range(minutes(start), minutes(end), 30)]
    enabled = panel.locator(".time_cell:not(.noSelect)")
    enabled.first.wait_for()
    valid = {compact(v) for v in enabled.all_inner_texts()}
    missing = next((v for v in slots if v not in valid), None)
    if missing:
        if missing[:5] < now().strftime("%H:%M"):
            raise Stop(f"{missing} 已过期，请换一个时段。")
        raise RetryablePage(f"{missing} 暂不可选")
    panel.get_by_text(slots[0], exact=True).click()
    panel.locator(".time_cell.oneSelect").filter(has_text=slots[0]).wait_for(timeout=3000)
    if len(slots) > 1:
        panel.get_by_text(slots[-1], exact=True).click()
    panel.locator(".time_area").filter(has_text=re.compile(
        rf"^\s*{start}\s*至\s*{end}\s*$")).wait_for(timeout=3000)
    # 仅等待网页自己的座位刷新完成，不直接请求接口。
    with page.expect_response(lambda r: on_site(r.url) and
                              urlsplit(r.url).path.endswith("/getusedseatnums")) as update:
        panel.locator(".time_sure").filter(has_text="确认").click()
    if not update.value.ok:
        raise RetryablePage(f"HTTP {update.value.status}")
    if update.value.finished():
        raise RetryablePage("座位状态加载中断")
    panel.wait_for(state="hidden")
    page.locator(".seat-number").first.wait_for()
    page.wait_for_timeout(300)
    if compact(page.locator(".o_use em").inner_text()) != f"{start}-{end}":
        raise Stop("网页未确认所选时间。")


def pick_seat(page, plan):
    # 只接受普通可选样式，灰色、未知状态及无编号座位全部排除。
    free = page.locator('.seat-div:has(> [class="seat-inner-div"]) > .seat-number')
    nums = {v.strip() for v in free.all_inner_texts() if re.fullmatch(r"\d{3}", v.strip())}
    number = choose(nums, plan["seats"], plan["fallback"])
    if not number:
        if plan["fallback"]:
            raise RetryablePage("这个时段暂时没有可选座位")
        raise RetryablePage("暂时没有符合偏好的空位")
    seat = free.filter(has_text=re.compile(f"^{number}$")).locator("..")
    seat.click()
    page.locator(".seat-div:has(.seat-blue) .seat-number").filter(has_text=number).wait_for()
    return number


def check_order(page, day, start, end, number):
    check_room(page, day)
    if (compact(page.locator(".o_use em").inner_text()) != f"{start}-{end}"
            or compact(page.locator(".o_use_res").inner_text()) != number
            or page.locator(".seat-div:has(.seat-blue) .seat-number").all_inner_texts() != [number]):
        raise Stop("页面显示的座位或时段发生变化，已停止。")
    submit = page.locator(".order_bottom .order_submit:not(.noClick)").filter(
        has_text=re.compile(r"^\s*提交\s*$"))
    submit.wait_for()
    return submit


def claim(path):
    path.parent.mkdir(exist_ok=True)
    try:
        path.touch(exist_ok=False)
    except FileExistsError:
        raise Stop("今天已尝试提交，请在学校预约记录里核对。")


def check_result(page, day, start, end):
    for _ in range(30):
        page.wait_for_timeout(500)
        if not on_site(page.url):
            break
        if page.locator(CHALLENGE).count():
            raise Stop("需要人工验证，未确认成功，请查看预约记录。")
        body = page.locator("body").inner_text()
        text = compact(body)
        if re.search("预约失败|座位已被|已被预约|预约冲突|时间冲突|已被占用|未预约成功|预约不成功", text):
            raise Stop("网站提示预约失败或冲突，请查看预约记录。")
        if re.search("安全验证|滑块验证|验证码|确认预约|是否.*提交", text):
            break
        if any(re.fullmatch(r"(?:座位)?预约成功[！!。]?", compact(line)) for line in body.splitlines()) or any(
                day + start + "-" + end in compact(t) and ROOM in compact(t)
                for t in page.locator(".s_now:visible").all_inner_texts()):
            return
    raise Stop("提交后未能确认结果，可能需要人工确认或验证。请查看预约记录，不自动重试。")


def run(preview=None):
    live = preview is None
    today = now().date()
    day = today.isoformat()
    plan = read()
    row = for_day(plan, today) if live else preview
    if not row:
        return f"定时检查完成，{day} 周{'一二三四五六日'[today.weekday()]} 没有预约计划。"
    start, end = period(*row)
    if not live and now().strftime("%H:%M") >= end:
        raise Stop(f"今天的 {start}–{end} 已结束。试运行只查今天，安排明天请用「添加日期」。")
    if not plan["seats"] and not plan["fallback"]:
        raise Stop("未设置座号。")
    marker = ROOT / "records" / (day + ".attempt")
    release = now().replace(hour=7, minute=1, second=0, microsecond=0)
    deadline = release.replace(minute=5)
    if live:
        if marker.exists():
            raise Stop("今天已尝试提交，跳过。")
        if not release <= now() < deadline:
            raise Stop("不在定时执行窗口（07:01 至 07:05）内，跳过。")
    log(f"{'定时任务启动，尚未提交' if live else '试运行'}  {day}  {ROOM}  {start}–{end}")
    with sync_playwright() as pw:
        context = launch(pw, headless=True)
        page = None
        phase = "打开预约页"
        try:
            page, number, submit = prepare_order(context, live, release, deadline, plan, start, end)
            info = f"{day}  {ROOM}  {number} 号  {start}–{end}"
            if not live:
                return f"试选成功，未提交。{info}"
            if read() != plan or not release <= now() < deadline:
                raise Stop("设置已改变或不在执行时间内，跳过。")
            phase = "提交并核对结果"
            claim(marker)
            log("尝试提交一次  " + info)
            submit.click()
            check_result(page, day, start, end)
            return "已确认预约成功  " + info
        except Error as exc:
            if page and not page.is_closed():
                check_interruption(page)
            if phase == "提交并核对结果":
                raise Stop("提交结果无法确认，请查看预约记录。") from exc
            reason = failure_code(exc)
            route = urlsplit(page.url).path if page and not page.is_closed() else ""
            page_names = {BASE + "index": "预约首页", BASE + "list": "阅览室列表", BASE + "select": "选座页"}
            location = page_names.get(route, "其他页面")
            raise Stop(f"{phase}失败（{location}，{reason}）。") from None
        finally:
            context.close()


def main(args):
    if args != ["--scheduled"] and not (len(args) == 3 and args[0] == "--preview"):
        log("请从设置界面试运行或启用定时任务。")
        return 2
    try:
        with keep_awake(args == ["--scheduled"]):
            result = run(args[1:] or None)
    except LoginError as exc:
        log(str(exc) + (" 本次定时任务停止，不再重试。" if args == ["--scheduled"] else ""))
        return 1
    except (Stop, ValueError) as exc:
        log(str(exc))
        return 1
    except Error:
        log("浏览器无法启动或已关闭，请关闭预约登录窗口再试。")
        return 1
    except Exception as exc:
        log(f"运行错误 {type(exc).__name__}，请检查设置和预约记录。")
        return 1
    log(result)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
