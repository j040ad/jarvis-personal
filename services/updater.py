"""services/updater.py — Auto-atualização do JARVIS Personal via GitHub."""
import json, logging, subprocess, threading, time, urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)
REPO_OWNER       = "j040ad"
REPO_NAME        = "jarvis-personal"
CHECK_INTERVAL_S = 300
ROOT = Path(__file__).parent.parent

def _get_json(url):
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "JARVIS-Personal-Updater/1.0",
            "Accept": "application/vnd.github.v3+json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        logger.debug(f"GitHub API: {e}"); return {}

def get_local_commit():
    try:
        r = subprocess.run(["git","rev-parse","HEAD"], capture_output=True,
                           text=True, cwd=str(ROOT), timeout=5)
        return r.stdout.strip()[:40]
    except Exception: return ""

def get_remote_commit():
    data = _get_json(f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/commits/main")
    if not data: return "", "", ""
    return (data.get("sha","")[:40],
            data.get("commit",{}).get("message","").split("\n")[0][:80],
            data.get("commit",{}).get("author",{}).get("date","")[:10])

def apply_update(on_progress=None):
    try:
        git = next((p for p in [
            r"C:\Program Files\Git\bin\git.exe",
            r"C:\Program Files\Git\cmd\git.exe", "git"
        ] if Path(p).exists() or p == "git"), "git")
        proc = subprocess.Popen([git, "pull", "--rebase", "origin", "main"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            cwd=str(ROOT), encoding="utf-8", errors="replace")
        lines = []
        for line in proc.stdout:
            line = line.strip()
            if line:
                lines.append(line)
                if on_progress: on_progress(line)
        proc.wait(timeout=60)
        return (proc.returncode == 0, "\n".join(lines[-3:]) or "OK")
    except Exception as e:
        return False, str(e)

class AutoUpdater:
    def __init__(self, on_update_available=None):
        self._on_update = on_update_available
        self._running   = False
        self._notified  = set()

    def start(self):
        if self._running: return
        self._running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self): self._running = False

    def check_now(self):
        local = get_local_commit()
        sha, msg, _ = get_remote_commit()
        if not sha or not local or sha == local: return False, sha, msg, 0
        return True, sha, msg, 1

    def _loop(self):
        time.sleep(30)
        while self._running:
            try:
                has, sha, msg, n = self.check_now()
                if has and sha and sha not in self._notified:
                    self._notified.add(sha)
                    if self._on_update: self._on_update(sha, msg, n)
            except Exception as e:
                logger.debug(f"AutoUpdater: {e}")
            for _ in range(CHECK_INTERVAL_S * 10):
                if not self._running: return
                time.sleep(0.1)