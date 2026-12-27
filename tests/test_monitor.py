import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import monitor_fivem as monitor


class FakeDiscord(HTTPServer):
    def __init__(self):
        self.received = []
        self.refuse_first = True
        super().__init__(("127.0.0.1", 0), Handler)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.server.refuse_first:
            self.server.refuse_first = False
            self.send_response(429)
            self.send_header("Retry-After", "0.1")
        else:
            self.server.received.append(json.loads(body))
            self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


class ParsingTests(unittest.TestCase):
    def test_script_name_comes_from_the_console_prefix(self):
        line = monitor.clean_line("\x1b[31m[ script:qb-garages] SCRIPT ERROR: @qb-garages/client.lua:12: nil value\x1b[0m\n")
        script, detail = monitor.extract_error_details(line)
        self.assertEqual(script, "script:qb-garages")
        self.assertIn("client.lua:12", detail)

    def test_line_without_prefix(self):
        self.assertEqual(monitor.extract_error_details("Error: no license key")[1], "no license key")
        self.assertEqual(monitor.extract_error_details("error")[0], "Unknown Script")

    def test_long_errors_stay_inside_discord_limits(self):
        payload = monitor.build_payload("[ script:x] error " + "`" * 5000, timedelta(hours=1))
        for field in payload["embeds"][0]["fields"]:
            self.assertLessEqual(len(field["value"]), 1024)


class ConfigTests(unittest.TestCase):
    def write(self, folder, text):
        path = pathlib.Path(folder) / "config.json"
        path.write_text(text, encoding="utf-8")
        return path

    def test_problems_are_explained(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(monitor.ConfigError, "config.example.json"):
                monitor.load_config(pathlib.Path(folder) / "config.json")
            with self.assertRaisesRegex(monitor.ConfigError, "forward slashes"):
                monitor.load_config(self.write(folder, '{"server_path": "C:\\FXServer"}'))
            with self.assertRaisesRegex(monitor.ConfigError, "webhook_url"):
                monitor.load_config(self.write(folder, json.dumps({"server_path": sys.executable})))


class EndToEndTest(unittest.TestCase):
    def test_errors_reach_the_webhook_once(self):
        discord = FakeDiscord()
        threading.Thread(target=discord.serve_forever, daemon=True).start()
        script = "print('all good'); print('[ script:shop] SCRIPT ERROR: boom'); print('[ script:shop] SCRIPT ERROR: boom')"
        config = {"command": [sys.executable, "-c", script], "directory": tempfile.gettempdir()}
        sender = monitor.DiscordSender(f"http://127.0.0.1:{discord.server_port}/")
        self.assertEqual(monitor.run_server(config, sender), 0)
        sender.finish()
        discord.shutdown()
        discord.server_close()
        self.assertEqual(len(discord.received), 1)
        self.assertIn("boom", json.dumps(discord.received[0]))


@unittest.skipIf(os.name == "nt", "start.sh is for Linux")
class LinuxTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="fivem $(touch hacked) ")
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)
        source = pathlib.Path(monitor.__file__).parent
        for name in ("monitor_fivem.py", "start.sh"):
            (self.folder / name).write_bytes((source / name).read_bytes())
        (self.folder / "start.sh").chmod(0o755)
        self.server = self.folder / "run.sh"
        self.server.write_text("""#!/bin/bash
trap 'echo bye > stopped; echo saved; kill $!; exit 0' TERM
sleep 60 &
echo "got $1 $2"
wait
""", encoding="utf-8")
        self.server.chmod(0o755)
        self.config = {
            "server_path": str(self.server),
            "server_args": ["+exec", "my server.cfg"],
            "webhook_url": "https://discord.com/api/webhooks/1/x",
        }

    def start(self):
        (self.folder / "config.json").write_text(json.dumps(self.config), encoding="utf-8")
        program = subprocess.Popen([str(self.folder / "start.sh")], cwd="/", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(program.stdout.close)
        self.addCleanup(program.kill)
        return program

    def test_kill_stops_the_server_too(self):
        program = self.start()
        self.assertEqual(program.stdout.readline(), "got +exec my server.cfg\n")
        program.send_signal(signal.SIGTERM)
        self.assertEqual(program.wait(timeout=20), 0)
        self.assertTrue((self.folder / "stopped").exists())
        self.assertRegex(program.stdout.read(), r"saved\s+\[monitor\] Stopped\.")

    def test_a_script_without_the_right_to_run_is_explained(self):
        self.server.chmod(0o644)
        program = self.start()
        self.assertIn("chmod +x", program.communicate(timeout=20)[0])
        self.assertEqual(program.returncode, 1)


if __name__ == "__main__":
    unittest.main()
