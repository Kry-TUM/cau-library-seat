"""离线测试。用模拟页面检查提交条件，不连接学校。"""
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import plan
import browser
import reserve as r


class TestLogin(unittest.TestCase):
    def test_local_link_only(self):
        url = "https://lib.cau.edu.cn/reserve/front/third/apps/seatengine/index"
        with TemporaryDirectory() as folder, patch.object(browser, "ROOT", Path(folder)):
            f = Path(folder) / "library-url.txt"
            self.assertRaises(browser.LoginError, browser.reservation_url)
            for invalid in [url.replace("https:", "http:"), url.replace(".cn/", ".cn.example/"), url + "/../other"]:
                f.write_text(invalid, encoding="utf-8")
                self.assertRaises(browser.LoginError, browser.reservation_url)
            f.write_text(url + "?example=1\n", encoding="utf-8-sig")
            self.assertEqual(browser.reservation_url(), url + "?example=1")

    def check_form(self, response, reset=False):
        page = MagicMock(url=browser.SCHOOL_LOGIN_ORIGIN + "/tpass/login")
        page.locator.return_value.count.return_value = 0
        form = page.locator.return_value
        form.evaluate.return_value = browser.SCHOOL_LOGIN_ORIGIN
        fields = [MagicMock() for _ in range(3)]
        form.locator.side_effect = fields
        user, password, button = fields
        user.input_value.return_value = "example"
        password.input_value.return_value = "" if reset else "dummy"
        click = button.filter.return_value.click

        def find_text(pattern):
            result = MagicMock()
            matched = pattern in response if isinstance(pattern, str) else pattern.search(response)
            result.filter.return_value.count.return_value = int(bool(matched) and click.called)
            return result

        page.get_by_text.side_effect = find_text
        with patch.object(browser, "load_login", return_value=("example", "dummy")):
            with self.assertRaises(browser.LoginError) as error:
                browser.automatic_login(page)
        user.fill.assert_called_once_with("example", timeout=5000)
        password.fill.assert_called_once_with("dummy", timeout=5000)
        self.assertEqual(click.call_count, 0 if reset else 1)
        self.assertEqual(isinstance(error.exception, browser.TemporaryLoginError),
                         response in ("登录失败", "请输入用户名或密码"))
        return str(error.exception)

    def test_changed_input_stops_before_submit(self):
        self.assertIn("未提交", self.check_form("", reset=True))

    def test_login_feedback(self):
        for text, detail in [("用户名或密码错误", "账号或密码有误"), ("账号已被锁定", "受限"),
                             ("登录失败", "原因未确定"), ("请填写验证码", "二次验证"),
                             ("请输入用户名或密码", "未进入预约页")]:
            with self.subTest(text=text):
                self.assertIn(detail, self.check_form(text))


class TestPlan(unittest.TestCase):
    def setUp(self):
        logger = patch.object(r, "log")
        logger.start()
        self.addCleanup(logger.stop)

    def reach_room(self, context, live, release, deadline):
        with patch.object(r, "pick_time"), patch.object(r, "pick_seat"), patch.object(r, "check_order"):
            return r.prepare_order(context, live, release, deadline, {}, "19:00", "23:00")[0]

    def test_result_messages(self):
        page = MagicMock(url="https://lib.cau.edu.cn" + r.BASE + "select")
        page.locator.return_value.count.return_value = 0
        body = page.locator.return_value.inner_text
        body.return_value = "东馆\n预约成功！"
        r.check_result(page, "2026-12-25", "19:00", "23:00")
        for message in ["未预约成功", "预约成功后请签到", "请完成安全验证"]:
            body.return_value = message
            self.assertRaises(r.Stop, r.check_result, page, "2026-12-25", "19:00", "23:00")

    def test_late_preview_and_unplanned_friday(self):
        data = dict(week=[None] * 7, dates={}, seats=["014"], fallback=False)
        with patch.object(r, "read", return_value=data), patch.object(r, "launch") as browser, \
                patch.object(r, "now", return_value=datetime(2026,12,25,23,50,tzinfo=plan.ZONE)):
            self.assertRaisesRegex(r.Stop, "已结束", r.run, ["12:30","23:00"])
            self.assertIn("周五 没有预约计划", r.run())
            browser.assert_not_called()

    def test_release_on_failure(self):
        with patch.object(r.ctypes, "windll", create=True) as api, patch.object(r.sys, "platform", "win32"):
            change = api.kernel32.SetThreadExecutionState
            change.return_value = 0x80000000
            with r.keep_awake(False):
                change.assert_not_called()
            with self.assertRaises(r.Stop), r.keep_awake(True):
                raise r.Stop("网络异常")
            self.assertEqual([item.args for item in change.call_args_list],
                             [(0x80000001,), (0x80000000,)])

    def test_network_after_wake(self):
        release = datetime(2026, 12, 22, 7, 1, tzinfo=plan.ZONE)
        start = release
        current = start
        attempts = []

        def advance(seconds):
            nonlocal current
            current += timedelta(seconds=seconds)

        def navigate(context, *, timeout):
            attempts.append((current - start).total_seconds())
            if len(attempts) <= 3:
                advance(12)
                raise r.Error("net::ERR_PROXY_CONNECTION_FAILED at https://example.invalid/?token=private")
            return "connected"

        with patch.object(r, "entry", side_effect=navigate), patch.object(r.time, "sleep", side_effect=advance), \
                patch.object(r, "now", side_effect=lambda: current), patch.object(r, "log") as logs, \
                patch.object(r, "automatic_login", return_value=False), patch.object(r, "home"), patch.object(r, "open_room"):
            self.assertEqual(self.reach_room(None, True, release, release.replace(minute=5)), "connected")
            self.assertEqual(attempts, [0, 60, 120, 180])
            self.assertIn("07:02:00", str(logs.call_args_list))
            self.assertIn("ERR_PROXY_CONNECTION_FAILED", str(logs.call_args_list))
            self.assertNotIn("private", str(logs.call_args_list))

    def test_redirect_then_recovery(self):
        release = datetime(2026, 12, 23, 7, 1, tzinfo=plan.ZONE)
        portal = MagicMock(url="https://network.invalid/login?token=private")
        home = MagicMock(url="https://lib.cau.edu.cn" + r.BASE + "index")
        for page in (portal, home):
            page.locator.return_value.count.return_value = 0
            page.get_by_text.return_value.first.is_visible.return_value = False
        with patch.object(r, "entry", side_effect=[portal, home]), patch.object(r, "open_room") as enter, \
                patch.object(r, "now", return_value=release), patch.object(r.time, "sleep") as pause, \
                patch.object(r, "log") as logs:
            self.assertIs(self.reach_room(None, True, release, release.replace(minute=5)), home)
            pause.assert_called_once_with(60)
            enter.assert_called_once()
            self.assertIn("网络是否需要认证", str(logs.call_args_list))
            self.assertNotIn("private", str(logs.call_args_list))

    def test_continuous_outage(self):
        release = datetime(2026, 12, 22, 7, 1, tzinfo=plan.ZONE)
        current = release + timedelta(seconds=3)

        def advance(seconds):
            nonlocal current
            current += timedelta(seconds=seconds)

        with patch.object(r, "entry", side_effect=r.TimeoutError("timeout")) as enter, \
                patch.object(r.time, "sleep", side_effect=advance), patch.object(r, "log"), \
                patch.object(r, "now", side_effect=lambda: current):
            self.assertRaisesRegex(r.Stop, "07:05", self.reach_room, None, True, release, release.replace(minute=5))
            self.assertEqual(enter.call_count, 4)
            self.assertEqual(current.strftime("%H:%M:%S"), "07:04:03")

    def test_navigation_retry_limits(self):
        release = r.now()
        deadline = release + timedelta(minutes=5)
        for detail in ("ERR_CERT_DATE_INVALID", "HTTP 403", "HTTP 429"):
            with self.subTest(detail=detail), patch.object(r, "entry", side_effect=r.Error(detail)) as enter:
                self.assertRaisesRegex(r.Stop, detail, self.reach_room, None, True, release, deadline)
                enter.assert_called_once()
        with patch.object(r, "entry", side_effect=r.TimeoutError("timeout")), patch.object(r.time, "sleep") as pause:
            self.assertRaisesRegex(r.Stop, "加载超时", self.reach_room, None, False, release, deadline)
            pause.assert_not_called()

    def test_priority(self):
        preferred = ["003", "002"]
        self.assertEqual(plan.choose({"001", "002", "003"}, preferred, False), "003")
        self.assertEqual(plan.choose({"001", "002"}, preferred, False), "002")
        self.assertIsNone(plan.choose({"001"}, preferred, False))
        self.assertEqual(plan.choose({"001"}, preferred, True), "001")
        self.assertEqual(plan.seats("12,013，14 012"), ["012", "013", "014"])
        for text in ("171", "0", "-1"):
            self.assertRaises(ValueError, plan.seats, text)

    def test_period(self):
        for start, end in [("07:00", "07:00"), ("06:30", "08:00"), ("20:00", "23:45"),
                           ("23:00", "12:30"), ("09:00", "24:00")]:
            self.assertRaises(ValueError, plan.period, start, end)
        self.assertEqual(plan.period("07:00", "23:30"), ["07:00", "23:30"])

    def test_save(self):
        with TemporaryDirectory() as directory, patch.object(plan, "PLAN", Path(directory)/"example.json"):
            data = plan.read()
            self.assertFalse(any(data["week"]))
            day = date(2026, 12, 21)
            data["week"][day.weekday()] = ["08:30", "15:00"]
            self.assertEqual(plan.for_day(data, day), ["08:30", "15:00"])
            data["dates"][day.isoformat()] = None
            plan.save(data)
            self.assertIsNone(plan.for_day(plan.read(), day))
            data["dates"][day.isoformat()] = ["09:00", "09:30"]
            plan.save(data)
            self.assertEqual(plan.for_day(plan.read(), day), ["09:00", "09:30"])

    def test_existing(self):
        page = MagicMock(url=r.BASE)
        page.url = "https://lib.cau.edu.cn" + r.BASE + "index"
        page.locator.return_value.count.return_value = 0
        page.get_by_text.return_value.first.is_visible.return_value = False
        page.locator.return_value.all_inner_texts.return_value = ["待履约 2026-12-21"]
        with self.assertRaisesRegex(r.Stop, "已有当天预约"):
            r.home(page, "2026-12-21", True)

    def test_school_sign_in_redirect(self):
        page = MagicMock(url="https://onecas.cau.edu.cn/tpass/login?service=example")
        page.locator.return_value.count.return_value = 0
        page.get_by_text.return_value.filter.return_value.count.return_value = 0
        with self.assertRaisesRegex(r.RetryablePage, "学校网站要求重新登录"):
            r.verify(page, "index")

    def test_login_retry_until_cutoff(self):
        release = datetime(2026, 12, 26, 7, 1, tzinfo=plan.ZONE)
        current = release + timedelta(seconds=3)
        times = []

        def advance(seconds):
            nonlocal current
            current += timedelta(seconds=seconds)

        def login(page):
            times.append(current.strftime("%H:%M:%S"))
            advance(10)
            raise browser.TemporaryLoginError("学校页面提示登录失败，原因未确定。")

        with patch.object(r, "entry"), patch.object(r, "automatic_login", side_effect=login), \
                patch.object(r.time, "sleep", side_effect=advance) as pause, patch.object(r, "log") as logs, \
                patch.object(r, "now", side_effect=lambda: current), patch.object(r, "open_room") as room:
            self.assertRaisesRegex(r.Stop, "07:05", self.reach_room, None, True, release, release.replace(minute=5))
            self.assertEqual(times, ["07:01:03", "07:02:03", "07:03:03", "07:04:03"])
            self.assertEqual([call.args for call in pause.call_args_list], [(50,)] * 3)
            self.assertIn("第 4 轮", str(logs.call_args_list))
            self.assertIn("自动登录失败", str(logs.call_args_list))
            room.assert_not_called()

    def test_login_recovery_then_available_seat(self):
        release = datetime(2026, 12, 26, 7, 1, tzinfo=plan.ZONE)
        page = MagicMock()
        with patch.multiple(r, now=MagicMock(return_value=release), log=MagicMock(),
                            entry=MagicMock(return_value=page), home=MagicMock(), open_room=MagicMock(),
                            automatic_login=MagicMock(side_effect=[browser.TemporaryLoginError("登录超时"), True, False]),
                            pick_time=MagicMock(), check_order=MagicMock()), patch.object(r.time, "sleep") as pause:
            page.locator.return_value.all_inner_texts.side_effect = [[], ["012"]]
            data = dict(seats=["012"], fallback=False)
            result = r.prepare_order(None, True, release, release.replace(minute=5), data, "12:30", "23:00")
            self.assertEqual(result[1], "012")
            self.assertEqual(r.entry.call_count, 3)
            self.assertEqual([call.args for call in pause.call_args_list], [(60,), (60,)])
            r.check_order.assert_called_once()

    def test_login_rejection_and_preview_do_not_retry(self):
        release = datetime(2026, 12, 26, 7, 1, tzinfo=plan.ZONE)
        with patch.object(r, "entry"), patch.object(r, "automatic_login") as login, \
                patch.object(r.time, "sleep") as pause, patch.object(r, "log"), patch.object(r, "now", return_value=release):
            login.side_effect = browser.LoginError("账号或密码有误")
            self.assertRaises(browser.LoginError, self.reach_room, None, True, release, release.replace(minute=5))
            login.side_effect = browser.TemporaryLoginError("网页登录超时")
            self.assertRaisesRegex(r.Stop, "超时", self.reach_room, None, False, release, release.replace(minute=5))
            self.assertEqual(login.call_count, 2)
            pause.assert_not_called()

    def test_submit_once(self):
        data = dict(week=[["12:30", "23:00"]] * 7, dates={}, seats=["012"], fallback=False)
        with TemporaryDirectory() as directory, patch.multiple(
            r, ROOT=Path(directory), now=MagicMock(return_value=datetime(2026,12,21,7,1,tzinfo=plan.ZONE)),
            read=MagicMock(return_value=data), log=MagicMock(), sync_playwright=MagicMock(),
            launch=MagicMock(), entry=MagicMock(), automatic_login=MagicMock(return_value=False),
            home=MagicMock(), open_room=MagicMock(),
            pick_time=MagicMock(), pick_seat=MagicMock(return_value="012"), check_order=MagicMock(),
            check_result=MagicMock(side_effect=r.Stop("结果未知"))
        ):
            self.assertIn("未提交", r.run(["12:30", "23:00"]))
            submit = r.check_order.return_value.click
            submit.assert_not_called()
            r.open_room.side_effect = [r.TimeoutError("列表加载超时"), None, None, None]
            r.pick_time.side_effect = [r.TimeoutError("时段超时"), None, None]
            r.pick_seat.side_effect = [r.TimeoutError("选座超时"), "012"]
            page = r.entry.return_value
            page.url = "https://lib.cau.edu.cn" + r.BASE + "list"
            page.locator.return_value.count.return_value = 0
            page.get_by_text.return_value.first.is_visible.return_value = False
            with patch.object(r.time, "sleep") as pause:
                self.assertRaisesRegex(r.Stop, "结果未知", r.run)
                self.assertEqual([call.args for call in pause.call_args_list], [(60,)] * 3)
            self.assertRaisesRegex(r.Stop, "今天已尝试", r.run)
            self.assertEqual(r.open_room.call_count, 5)
            submit.assert_called_once()

    def test_outside_time(self):
        data = dict(week=[["12:30", "23:00"]] * 7, dates={}, seats=["012"], fallback=False)
        with TemporaryDirectory() as directory, patch.object(r, "ROOT", Path(directory)), \
                patch.object(r, "read", return_value=data), patch.object(r, "now") as current, \
                patch.object(r, "sync_playwright") as browser:
            for h, m, s in [(6,58,30), (7,0,0), (7,0,59), (7,5,0), (8,0,0)]:
                with self.subTest(time=(h,m,s)):
                    current.return_value = datetime(2026,12,21,h,m,s,tzinfo=plan.ZONE)
                    self.assertRaisesRegex(r.Stop, "不在定时执行窗口", r.run)
                    browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
