<p align="center"><img src="docs/header.svg" width="100%" alt="A server console on the left. One red error line travels to a Discord message on the right."></p>

# FiveM Error Logs

Your FiveM server already tells you what is broken. It just tells the console, at 3 AM, between nine hundred lines of `Started resource`.

This small Python program starts your server for you, reads along with the console, and sends every error line to a Discord channel.

- **Nothing to install in the server.** It is not a FiveM resource. It runs next to the server, so it costs no resmon time and works with QBCore, Qbox, ESX or nothing at all.
- **Each error once.** A script that fails every tick gives you one message, not a flood.
- **You keep the console.** Everything is still printed, and you can still type commands.
- **It brings the server back.** If the server stops, it is started again after 10 seconds.

## What you need

- Windows or Linux with a FiveM server ([FXServer](https://docs.fivem.net/docs/server-manual/setting-up-a-server/))
- [Python 3.9 or newer](https://www.python.org/downloads/) (on Windows, tick **Add python.exe to PATH** in the installer)
- A Discord webhook: *Channel settings > Integrations > Webhooks > New Webhook > Copy Webhook URL*

## Set it up

**Windows**

```bat
git clone https://github.com/Korivash/FiveM-Error-Logs.git
cd FiveM-Error-Logs
pip install -r requirements.txt
copy config.example.json config.json
```

**Linux.** On Debian and Ubuntu this needs the package `python3-venv`.

```bash
git clone https://github.com/Korivash/FiveM-Error-Logs.git ~/FiveM-Error-Logs
cd ~/FiveM-Error-Logs
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config.example.json config.json && chmod 600 config.json
```

Open `config.json` and fill it in:

```json
{
  "server_path": "C:/FXServer/server/FXServer.exe",
  "server_args": ["+exec", "server.cfg"],
  "server_directory": "C:/FXServer/server-data",
  "webhook_url": "https://discord.com/api/webhooks/your-id/your-token",
  "restart_delay_seconds": 10
}
```

On Linux, the first three lines look like this:

```json
  "server_path": "/home/fivem/server/run.sh",
  "server_args": ["+exec", "server.cfg"],
  "server_directory": "/home/fivem/server-data",
```

| Setting | What it is |
|---|---|
| `server_path` | Full path to `FXServer.exe`, or to `run.sh` on Linux. Use forward slashes, JSON does not like single backslashes. |
| `server_args` | What you normally type after `FXServer.exe` or `run.sh`. Use `[]` if you start it without anything, as with txAdmin. |
| `server_directory` | The folder the server starts in, usually the one with `server.cfg`. Leave it out to use the folder of `server_path`. |
| `webhook_url` | Where the errors go. Keep it secret: anyone who has it can post in your channel. |
| `restart_delay_seconds` | How long to wait before a stopped server is started again. |

`config.json` is ignored by git, so your webhook does not end up on GitHub by accident.

## Run it

On Windows, double-click `errorlogstart.bat`. On Linux:

```bash
./start.sh
```

Use this **instead of** your usual start file, not next to it. Two servers on one port will not become friends.

Press `Ctrl+C` to stop the server and the monitor together.

**On Linux, as a service** that starts with the machine. If your copy is not in `~/FiveM-Error-Logs`, change the path in the file first. You cannot type commands into the server console this way; use txAdmin or RCON for that.

```bash
mkdir -p ~/.config/systemd/user
cp systemd/fivem-error-logs.service ~/.config/systemd/user/
systemctl --user enable --now fivem-error-logs
sudo loginctl enable-linger "$USER"
```

`systemctl --user stop fivem-error-logs` stops both, and `journalctl --user -fu fivem-error-logs` shows the console.

## What counts as an error

Any console line with the word `error` in it. The color of the message is yellow, orange if the line also says `warning`, and red if it says `critical`.

"Each error once" lasts until you restart the monitor. If the text changes, for example because it has a player ID in it, it counts as a new error.

## When it does not work

| What you see | What to do |
|---|---|
| `config.json not found` | Copy `config.example.json` to `config.json`. |
| `config.json is not valid JSON` | Almost always a Windows path. Write `C:/FXServer`, not `C:\FXServer`. |
| `Discord refused the message (404)` | The webhook was deleted. Make a new one. |
| The server cannot find `server.cfg` | `server_directory` must be the folder with `server.cfg` in it. |
| Nothing arrives, and you use txAdmin | Switch off **Quiet Mode** in the txAdmin settings. With it on, the server's output never reaches this window. |
| `server_path is not allowed to run` | `chmod +x` for `run.sh`, as the message says. |
| `'python' is not recognized` | Install Python again and tick **Add python.exe to PATH**. |

## Changing the code

It is one file, `monitor_fivem.py`. The tests start a pretend server and a pretend Discord, so you need neither:

```bash
python -m unittest discover -s tests -v
```

## License

[MIT](LICENSE). Use it on your server, change it, share it.
