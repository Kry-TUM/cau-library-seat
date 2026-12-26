"""Local WebView2 settings window. All system access stays in this process."""
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import date
from tkinter import messagebox

from credentials import LOGIN_FILE, clear_login, save_login
from plan import LOG, ROOT, now, period, read, save, seats

PYTHON = Path(sys.executable).with_name("python.exe")
PYTHONW = PYTHON.with_name("pythonw.exe")
HOST = ROOT / ".deps" / "SettingsWindow.exe"


def task(mode):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(ROOT / "schedule.ps1"), mode, str(PYTHONW)],
        capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=25)
    if result.returncode:
        if b"This task belongs to a different installation" in result.stderr:
            raise RuntimeError("另一个目录已启用定时任务。请先在原目录关闭定时，再使用此版本。")
        raise RuntimeError("无法操作 Windows 定时任务，请检查任务计划服务和系统时区。")
    return result.stdout.decode("ascii", "replace").strip()


def persist(data, enabling=False):
    week = data["week"]
    dates = data["dates"]
    if len(week) != 7 or type(data["fallback"]) is not bool:
        raise ValueError("每周计划格式有误。")
    for key in dates:
        if date.fromisoformat(key).isoformat() != key:
            raise ValueError("日期格式有误。")
    for row in [*week, *dates.values()]:
        if row is not None:
            period(*row)
    ordered = seats(data["numbers"])
    if not ordered and not data["fallback"]:
        raise ValueError("请填入座号，或允许选择其他空位。")
    if enabling and not (any(week) or any(v for k, v in dates.items() if k >= now().date().isoformat())):
        raise ValueError("请先选择至少一个预约日。")
    value = dict(week=week, dates=dates, seats=ordered, fallback=data["fallback"])
    save(value)
    return value


def browser_action(action, args):
    from browser import LoginError, reservation_url
    try:
        reservation_url()
    except LoginError as exc:
        raise ValueError(str(exc)) from None
    if action == "preview":
        start, end = period(*args["span"])
        saved = read()
        if seats(args["numbers"]) != saved["seats"] or args["fallback"] != saved["fallback"]:
            raise ValueError("座位偏好已修改，请先保存设置。")
        command = [str(ROOT / "reserve.py"), "--preview", start, end]
    else:
        command = [str(ROOT / "browser.py")]
        if action == "testLogin":
            command.append("--test-login")
    result = subprocess.run([str(PYTHON), "-X", "utf8", *command], cwd=ROOT,
                            capture_output=True, encoding="utf-8", errors="replace",
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if action == "login":
        if result.returncode:
            raise RuntimeError("登录未完成，请关闭其他预约窗口后重试。")
        return "已进入预约首页，登录有效。"
    lines = result.stdout.strip().splitlines()
    message = lines[-1] if lines else "测试未完成，请检查网络和 Edge。"
    if result.returncode:
        raise RuntimeError(message)
    return message


def handle(action, args):
    if action == "init":
        return dict(plan=read(), today=now().date().isoformat(), saved=LOGIN_FILE.exists())
    if action == "status":
        return task("status")
    if action == "save":
        return persist(args)
    if action == "enable":
        plan = persist(args, enabling=True)
        task("enable")
        return plan
    if action == "disable":
        task("disable")
        return None
    if action == "logs":
        return LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-300:] if LOG.exists() else []
    if action == "openLog":
        LOG.touch(exist_ok=True)
        os.startfile(LOG)
        return None
    if action == "seats":
        return seats(args)
    if action == "credentials":
        if not args["account"].strip() or not args["password"]:
            raise ValueError("请输入学号或工号和学校密码。")
        save_login(args["account"].strip(), args["password"])
        return True
    if action == "clear":
        clear_login()
        return False
    if action in ("preview", "login", "testLogin"):
        return browser_action(action, args)
    raise ValueError("未知操作。")


def main():
    with subprocess.Popen([str(HOST)], cwd=ROOT, text=True, encoding="utf-8",
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as host:
        for line in host.stdout:
            request = json.loads(line)
            reply = {"id": request["id"]}
            try:
                reply["result"] = handle(request["action"], request.get("args"))
            except (RuntimeError, ValueError) as error:
                reply["error"] = str(error)
            except (OSError, subprocess.SubprocessError):
                reply["error"] = "系统操作失败，请检查文件权限或任务计划服务。"
            except Exception:
                reply["error"] = "操作未完成，请检查当前设置。"
            finally:
                del request, line
            try:
                host.stdin.write(json.dumps(reply) + "\n")
                host.stdin.flush()
            except (BrokenPipeError, OSError):
                break


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        messagebox.showerror("预约设置", f"无法启动设置窗口，请检查本机 WebView2 组件。({type(exc).__name__})")
