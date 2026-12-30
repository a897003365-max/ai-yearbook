"""Validate usage statistics and keep totals separate from calendar-year records."""
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from math import sqrt

FIELDS = ("lifetimeTokens", "peakDailyTokens", "longestRunningTurnSec",
          "longestStreakDays", "currentStreakDays")


def format_tokens(number):
    for factor, unit in ((10**8, "亿"), (10**4, "万")):
        if number >= factor:
            rounded = (Decimal(number) / factor).quantize(Decimal(".1"), rounding=ROUND_HALF_UP)
            return str(rounded).removesuffix(".0"), unit
    return f"{number:,}", ""


def duration(seconds):
    for unit, label, divisor, rest in ((86400, "天", 3600, "小时"),
                                       (3600, "小时", 60, "分钟"), (60, "分钟", 1, "秒")):
        if seconds >= unit:
            n = (seconds % unit) // divisor
            return f"{seconds // unit} {label}" + (f" {n} {rest}" if n else "")
    return f"{seconds} 秒"


def integer(value):
    if type(value) is not int or value < 0:
        raise ValueError("用量、秒数和天数应为非负整数")
    return value


def parse_day(value):
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError
    return day


def parse_usage(data):
    if not isinstance(data, dict):
        raise ValueError("用量文件的根节点应为 JSON 对象")
    raw = data.get("summary")
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("summary 应为对象")
    summary = {key: raw.get(key) for key in FIELDS}
    for value in summary.values():
        if value is not None:
            integer(value)

    stamp = data.get("capturedAt")
    if stamp is not None:
        try:
            if not isinstance(stamp, str):
                raise ValueError
            parse_day(stamp[:10])
            if len(stamp) > 10:
                timestamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if stamp[10] not in "T " or timestamp.tzinfo is None:
                    raise ValueError
        except ValueError:
            raise ValueError("capturedAt 应为 YYYY-MM-DD 或带时区的 ISO 时间") from None

    rows = data.get("dailyUsageBuckets")
    if rows is not None and not isinstance(rows, list):
        raise ValueError("dailyUsageBuckets 应为数组")
    days = {}
    for row in rows or []:
        if not isinstance(row, dict) or not isinstance(row.get("startDate"), str):
            raise ValueError("每日记录需要 startDate 和 tokens")
        try:
            day = parse_day(row["startDate"])
        except ValueError:
            raise ValueError("startDate 应为有效日期，格式为 YYYY-MM-DD") from None
        if day in days:
            raise ValueError(f"{day} 的用量记录重复，请核实后保留一条")
        days[day] = integer(row.get("tokens"))
    return summary, stamp, days


def profile(data, year, source):
    """Only expose display strings and per-day colour levels to the page."""
    summary, stamp, days = parse_usage(data)
    facts = []
    total = summary.get("lifetimeTokens")
    if total is not None:
        number, unit = format_tokens(total)
        facts.append(dict(label="累计用量", value=number, unit=unit+" Token"))
    for key, label in [("peakDailyTokens", "单日峰值"), ("longestRunningTurnSec", "最长任务用时"),
                       ("longestStreakDays", "最长连续天数"), ("currentStreakDays", "采集时连续天数")]:
        val = summary.get(key)
        if val is None:
            continue
        if key == "peakDailyTokens":
            number, unit = format_tokens(val)
            unit += " Token"
        elif key == "longestRunningTurnSec":
            number, unit = duration(val), ""
        else:
            number, unit = str(val), "天"
        facts.append(dict(label=label, value=number, unit=unit))
    year_days = {d: v for d, v in days.items() if d.year == year}
    if not facts and not year_days:
        raise ValueError("缺少用量汇总和指定年份的记录，请省略用量页")
    info = dict(facts=facts, source=source + (" · 采集于 "+stamp[:10] if stamp else ""))
    if not year_days:
        return info
    positive = sorted(d for d, v in year_days.items() if v)
    origin = date(year, 1, 1)
    end = date(year+1, 1, 1)
    def offset(d):
        return (d-origin).days
    def md(d):
        return f"{d.month} 月 {d.day} 日"
    def span(a, b):
        return md(a) if a == b else md(a)+"至 "+md(b)
    peak = max(year_days.values())
    levels = []
    for i in range(offset(end)):
        value = year_days.get(origin+timedelta(days=i))
        levels.append(-1 if value is None else (1+round(4*sqrt(value/peak)) if value else 0))
    ranges = []
    for d in positive:
        if not ranges or d != ranges[-1][1]+timedelta(days=1):
            ranges.append([d, d])
        else:
            ranges[-1][1] = d
    number, unit = format_tokens(sum(year_days.values()))
    choices = [dict(label="记录合计", value=number, unit=unit+" Token",
                    note=f"{year} 年有 {len(year_days)} 天记录，其中 {len(positive)} 天使用了 Token。")]
    if positive:
        top = next(d for d in positive if year_days[d] == peak)
        a, b = max(ranges, key=lambda pair: pair[1]-pair[0])
        n = (b-a).days+1
        number, unit = format_tokens(peak)
        choices.append(dict(label="单日峰值", value=number, unit=unit+" Token", start=offset(top),
                            length=1, note=f"{md(top)}的用量达到这段记录里的最高值。"))
        choices.append(dict(label="连续使用", value=str(n), unit="天", start=offset(a), length=n,
                            note=f"{span(a,b)}，连续 {n} 天有用量记录。"))
        a, b = ranges[-1]
        n = (b-a).days+1
        if a != origin+timedelta(days=choices[-1]["start"]):
            choices.append(dict(label="最近一段", value=str(n), unit="天", start=offset(a), length=n,
                                note=f"{span(a,b)}，这是有记录的最后一段。"))
    info["calendar"] = dict(year=year, levels=levels, choices=choices,
                            coverage=f"{year} 年 · {span(min(year_days), max(year_days))} · 仅统计有记录的日期")
    return info
