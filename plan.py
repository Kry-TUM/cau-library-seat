from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
PLAN = ROOT / "plan.json"
LOG = ROOT / "预约日志.log"
ZONE = timezone(timedelta(hours=8))
ROOM = "东馆-一层-自助阅览室"


def now():
    return datetime.now(ZONE)


def log(text):
    with LOG.open("a", encoding="utf-8") as stream:
        print(now().strftime("%Y-%m-%d %H:%M:%S"), text, file=stream)
    if sys.stdout:
        print(text, flush=True)


def clock(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def minutes(text):
    if not re.fullmatch(r"\d\d:(00|30)", text):
        raise ValueError("请按半小时填写时间，如 08:30。")
    hour, minute = map(int, text.split(":"))
    if not 420 <= hour * 60 + minute <= 1410:
        raise ValueError("自助阅览室的可选时间范围为 07:00 至 23:30。")
    return hour * 60 + minute


def period(start, end):
    if minutes(start) >= minutes(end):
        raise ValueError("结束时间要晚于开始时间。")
    return [start, end]


def seats(text):
    values = []
    for token in re.split(r"[,，、\s]+", text.strip()):
        if not token:
            continue
        if not re.fullmatch("[0-9]{1,3}", token) or not 1 <= int(token) <= 170:
            raise ValueError("座号必须为 001 至 170 之间的数字，用逗号隔开。")
        number = token.zfill(3)
        if number not in values:
            values.append(number)
    return values


def read():
    if not PLAN.exists():
        return {"week": [None] * 7, "dates": {}, "seats": [], "fallback": True}
    with PLAN.open(encoding="utf-8-sig") as stream:
        data = json.load(stream)
    if len(data["week"]) != 7 or type(data["fallback"]) is not bool:
        raise ValueError("设置格式错误。")
    for row in [*data["week"], *data["dates"].values()]:
        if row is not None:
            period(*row)
    for key in data["dates"]:
        datetime.strptime(key, "%Y-%m-%d")
    data["seats"] = seats(",".join(data["seats"]))
    return data


def save(data):
    temp = PLAN.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(PLAN)


def for_day(plan, date):
    return plan["dates"].get(date.isoformat(), plan["week"][date.weekday()])


def choose(available, preferred, fallback):
    for number in preferred:
        if number in available:
            return number
    return min(available) if fallback and available else None
