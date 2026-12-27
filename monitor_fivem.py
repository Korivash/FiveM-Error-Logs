import collections
import datetime
import json
import os
import pathlib
import queue
import re
import signal
import subprocess
import sys
import threading
import time

import requests

CONFIG_PATH = pathlib.Path(__file__).with_name("config.json")
WEBHOOK_PATTERN = re.compile(r"https://(?:\w+\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+")
ANSI_PATTERN = re.compile(r"\x1B(?:\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])")
SCRIPT_PATTERN = re.compile(r"\[\s*([^\]]+?)\s*\]\s*(.*)")

MAX_REMEMBERED = 1000
FIELD_LIMIT = 1000


class ConfigError(Exception):
    pass


class Terminated(KeyboardInterrupt):
    pass


def on_terminate(number, frame):
    raise Terminated


def load_config(path=CONFIG_PATH):
    try:
        config = json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ConfigError("config.json not found. Copy config.example.json to config.json and fill it in.")
    except json.JSONDecodeError as error:
        raise ConfigError(
            f"config.json is not valid JSON (line {error.lineno}): {error.msg}. "
            "Windows paths need forward slashes or double backslashes."
        )

    server = pathlib.Path(config.get("server_path", ""))
    if not server.is_file():
        raise ConfigError(f"server_path does not point to a file: {server}")
    if not os.access(server, os.X_OK):
        raise ConfigError(f'server_path is not allowed to run. Try: chmod +x "{server}"')
    if not WEBHOOK_PATTERN.fullmatch(config.get("webhook_url", "")):
        raise ConfigError("webhook_url is not a Discord webhook URL.")

    folder = pathlib.Path(config.get("server_directory") or server.parent)
    if not folder.is_dir():
        raise ConfigError(f"server_directory does not exist: {folder}")

    return {
        "command": [str(server), *config.get("server_args", [])],
        "directory": str(folder),
        "webhook_url": config["webhook_url"],
        "restart_delay": config.get("restart_delay_seconds", 10),
    }


def clean_line(text):
    return ANSI_PATTERN.sub("", text).strip()


def extract_error_details(line):
    match = SCRIPT_PATTERN.search(line)
    if match and match.group(2):
        return match.group(1), match.group(2)
    name, separator, detail = line.partition(":")
    if separator and detail.strip():
        return name.strip(), detail.strip()
    return "Unknown Script", line


def shorten(text, limit):
    return text if len(text) <= limit else text[: limit - 3] + "..."


def build_payload(line, uptime):
    script, detail = extract_error_details(line)
    lowered = detail.lower()
    if "critical" in lowered:
        color = 0xFF0000
    elif "warning" in lowered:
        color = 0xFFA500
    else:
        color = 0xFFFF00

    detail = shorten(detail.replace("```", "'''"), FIELD_LIMIT)
    return {
        "embeds": [{
            "title": "FiveM Server Error",
            "description": "An error was detected in the FiveM server console.",
            "color": color,
            "fields": [
                {"name": "Script Name", "value": f"**{shorten(script, 200)}**", "inline": False},
                {"name": "Error Detail", "value": f"```{detail}```", "inline": False},
                {"name": "Server Uptime", "value": f"**{str(uptime).split('.')[0]}**", "inline": True},
            ],
            "footer": {"text": "FiveM Error Monitor"},
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }]
    }


class DiscordSender:
    # Runs on its own thread: a slow Discord must never fill the server's output pipe and freeze it.
    def __init__(self, webhook_url):
        self.webhook_url = webhook_url
        self.seen = collections.OrderedDict()
        self.waiting = queue.Queue(maxsize=200)
        threading.Thread(target=self.run, daemon=True).start()

    def report(self, line, uptime):
        if line in self.seen:
            return
        self.seen[line] = True
        if len(self.seen) > MAX_REMEMBERED:
            self.seen.popitem(last=False)
        try:
            self.waiting.put_nowait(build_payload(line, uptime))
        except queue.Full:
            self.seen.pop(line, None)

    def run(self):
        while True:
            payload = self.waiting.get()
            try:
                self.send(payload)
            except requests.RequestException as error:
                print(f"[monitor] Could not reach Discord: {type(error).__name__}")
            finally:
                self.waiting.task_done()

    def send(self, payload):
        for _ in range(5):
            response = requests.post(self.webhook_url, json=payload, timeout=15)
            if response.status_code != 429:
                break
            time.sleep(float(response.headers.get("Retry-After", 2)))
        if not response.ok:
            print(f"[monitor] Discord refused the message ({response.status_code}): {response.text[:300]}")

    def finish(self, seconds=10):
        deadline = time.monotonic() + seconds
        while self.waiting.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.1)


def run_server(config, sender):
    started = datetime.datetime.now()
    process = subprocess.Popen(
        config["command"],
        cwd=config["directory"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        for raw in process.stdout:
            print(raw, end="", flush=True)
            line = clean_line(raw)
            if "error" in line.lower():
                sender.report(line, datetime.datetime.now() - started)
        return process.wait()
    except KeyboardInterrupt as stop:
        # Ctrl+C reaches the server by itself, a plain "kill" only reaches this program.
        if isinstance(stop, Terminated):
            process.terminate()
        try:
            print(process.communicate(timeout=15)[0], end="", flush=True)
        except subprocess.TimeoutExpired:
            process.kill()
        raise


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    signal.signal(signal.SIGTERM, on_terminate)
    try:
        config = load_config()
    except ConfigError as error:
        print(f"[monitor] {error}")
        return 1

    sender = DiscordSender(config["webhook_url"])
    try:
        while True:
            try:
                code = run_server(config, sender)
                print(f"[monitor] Server stopped with exit code {code}.")
            except OSError as error:
                print(f"[monitor] Could not start the server: {error}")
            print(f"[monitor] Starting again in {config['restart_delay']} seconds. Press Ctrl+C to stop.")
            time.sleep(config["restart_delay"])
    except KeyboardInterrupt:
        print("\n[monitor] Stopped.")
        sender.finish()
        return 0


if __name__ == "__main__":
    sys.exit(main())
