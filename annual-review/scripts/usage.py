"""从指定的本地 JSON 导入用量，或从明确选择的服务读取统计。"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from queue import Queue, Empty
from shutil import which
from subprocess import Popen, PIPE, DEVNULL, TimeoutExpired
import sys
from threading import Thread
from time import monotonic

from metrics import parse_usage


def fetch_codex():
    executable = which("codex")
    if not executable:
        raise RuntimeError("未找到 Codex CLI。可用 --input 指定本地用量文件。")
    process = Popen([executable, "app-server", "--listen", "stdio://"],
                    stdin=PIPE, stdout=PIPE, stderr=DEVNULL, text=True, encoding="utf-8")
    replies = Queue()

    def read():
        try:
            for line in process.stdout:
                msg = json.loads(line)
                if isinstance(msg, dict) and "id" in msg and "method" not in msg:
                    replies.put(msg)
        except ValueError:
            replies.put(RuntimeError("无法解析 Codex 返回的内容，请核对 CLI 版本。"))
        finally:
            replies.put(None)

    def send(payload):
        process.stdin.write(json.dumps(payload) + "\n")
        process.stdin.flush()

    def request(sequence, method, **kwargs):
        send(dict(id=sequence, method=method, **kwargs))
        deadline = monotonic() + 30
        while True:
            reply = replies.get(timeout=max(0, deadline - monotonic()))
            if isinstance(reply, RuntimeError):
                raise reply
            if reply is None:
                raise RuntimeError("Codex 未返回用量。请核对 CLI 版本和登录状态。")
            if reply["id"] == sequence:
                if "error" in reply:
                    code = reply["error"].get("code")
                    raise RuntimeError(f"{method} 请求失败（{code}）。请检查 Codex 版本、工作区和登录方式。")
                return reply["result"]

    worker = Thread(target=read, daemon=True)
    worker.start()
    try:
        request(1, "initialize", params={"clientInfo": {
            "name": "annual_review", "title": "Annual Review", "version": "1.0.0"}})
        send({"method": "initialized", "params": {}})
        return request(2, "account/usage/read")
    finally:
        try:
            process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            process.wait(timeout=3)
        except TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=3)
            except TimeoutExpired:
                process.kill()
                process.wait()
        worker.join()
        process.stdout.close()


def collect(data, include_daily):
    summary, stamp, days = parse_usage(data)
    output = {"summary": summary}
    if stamp is not None:
        output["capturedAt"] = stamp
    if include_daily and days:
        output["dailyUsageBuckets"] = [
            {"startDate": day.isoformat(), "tokens": days[day]} for day in sorted(days)]
    if not any(v is not None for v in summary.values()) and not output.get("dailyUsageBuckets"):
        raise ValueError("缺少用量汇总。只有每日记录时，请加 --daily。" if days else "没有可用的用量记录。")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, metavar="FILE", help="导入本地用量 JSON 文件")
    source.add_argument("--provider", choices=["codex"], help="使用已登录的 CLI 读取当前工作区用量")
    parser.add_argument("--out", type=Path, help="另存为新的本地 JSON 文件，默认只在终端显示")
    parser.add_argument("--daily", action="store_true", help="同时保留每日统计")
    args = parser.parse_args()
    if args.out and args.out.exists():
        parser.error("输出文件已存在，请使用新文件名。")
    try:
        if args.provider == "codex":
            data = fetch_codex()
            if isinstance(data, dict) and data.get("capturedAt") is None:
                data["capturedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        else:
            data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        result = json.dumps(collect(data, args.daily), ensure_ascii=False, indent=2)
        if args.out:
            with open(args.out, "x", encoding="utf-8",
                      opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
                output.write(result + "\n")
            print("用量统计已保存到", args.out)
        else:
            print(result)
    except Empty:
        sys.exit("Codex 读取超时。可用 --input 指定本地用量文件。")
    except (RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
