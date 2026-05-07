"""
services/jarvis_learner.py
JARVIS aprende observando o PC e estudando por conta própria.
- Monitora janela ativa, clipboard e processos
- Tira screenshots e analisa (com Claude Vision ou LLaVA)
- Sessões de estudo autônomo a cada hora
- Salva tudo no Obsidian e na memória
"""
import ctypes
import logging
import random
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

SCREENSHOT_DIR = Path(__file__).parent.parent / "jarvis_screenshots"
SCREENSHOT_DIR.mkdir(exist_ok=True)

# Tópicos de estudo autônomo
STUDY_TOPICS = [
    "últimas vulnerabilidades CVE críticas desta semana",
    "novas técnicas de reconhecimento em pentest",
    "melhores práticas de hardening em Windows",
    "ferramentas OSINT mais usadas por profissionais",
    "como funciona um ataque man-in-the-middle na prática",
    "técnicas de evasão de antivírus em red team",
    "análise de malware: o que observar no comportamento",
    "privacidade digital e anonimização de tráfego",
    "tendências em segurança de IoT e redes sem fio",
    "como automatizar pentest com Python",
    "forense digital: recuperação de evidências",
    "engenharia social: técnicas e defesas",
]


class JarvisLearner:
    """
    JARVIS aprende continuamente observando e estudando.
    Roda em background, zero interferência na UI.
    """

    def __init__(self, ai, memory, obsidian, db=None):
        self._ai       = ai
        self._memory   = memory
        self._obsidian = obsidian
        self._db       = db
        self._running  = False
        self._threads  = []

        # Estado observado
        self._last_window     = ""
        self._last_clipboard  = ""
        self._session_context = []   # o que foi visto nesta sessão
        self._on_insight      = None # callback quando aprende algo

    def set_on_insight(self, callback):
        """callback(insight: str) — chamado quando JARVIS aprende algo."""
        self._on_insight = callback

    def start(self):
        if self._running:
            return
        self._running = True
        for fn in [self._observe_loop, self._study_loop]:
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self._threads.append(t)
        logger.info("JarvisLearner iniciado")

    def stop(self):
        self._running = False

    # ── Observação do PC ──────────────────────────────────────────────────────

    def _observe_loop(self):
        """Observa o PC a cada 15 segundos."""
        time.sleep(10)
        while self._running:
            try:
                self._check_active_window()
                self._check_clipboard()
            except Exception as e:
                logger.debug(f"observe: {e}")
            time.sleep(15)

    def _get_active_window_title(self) -> str:
        try:
            hwnd   = ctypes.windll.user32.GetForegroundWindow()
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return ""
            buf = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value
        except Exception:
            return ""

    def _check_active_window(self):
        title = self._get_active_window_title()
        if not title or title == self._last_window:
            return
        self._last_window = title
        # Filtra janelas triviais
        skip = {"", "Área de Trabalho", "Desktop", "Task Switching"}
        if title in skip:
            return
        self._session_context.append(f"Janela: {title}")
        if len(self._session_context) > 20:
            self._session_context = self._session_context[-20:]

        # Detecta contextos importantes
        lower = title.lower()
        if any(k in lower for k in ["terminal", "cmd", "powershell", "bash"]):
            self._note_context("terminal", title)
        elif any(k in lower for k in ["code", "vscode", "pycharm", "notepad"]):
            self._note_context("editor", title)
        elif any(k in lower for k in ["browser", "chrome", "firefox", "edge"]):
            self._note_context("browser", title)
        elif any(k in lower for k in ["nmap", "wireshark", "metasploit", "burp"]):
            self._note_context("security_tool", title)

    def _note_context(self, ctx_type: str, detail: str):
        now = datetime.now().strftime("%H:%M")
        msg = f"[{now}] {ctx_type}: {detail}"
        logger.debug(f"Context: {msg}")
        if self._on_insight:
            self._on_insight(f"👁 {detail}", "observe")

    def _check_clipboard(self):
        """Lê clipboard — se tiver conteúdo novo e relevante, aprende."""
        try:
            import tkinter as tk
            root = tk.Tk()
            root.withdraw()
            content = root.clipboard_get()
            root.destroy()
            if not content or content == self._last_clipboard:
                return
            if len(content) < 10 or len(content) > 5000:
                return
            self._last_clipboard = content
            lower = content.lower()
            # Detecta IPs, CVEs, comandos, código
            import re
            if re.search(r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}', content):
                self._analyze_clipboard(content, "IP detectado no clipboard")
            elif re.search(r'CVE-\d{4}-\d+', content, re.I):
                self._analyze_clipboard(content, "CVE no clipboard")
            elif content.strip().startswith(("nmap", "python", "import", "sudo", "$", "#!")):
                self._analyze_clipboard(content, "Comando/código no clipboard")
        except Exception:
            pass

    def _analyze_clipboard(self, content: str, reason: str):
        logger.info(f"Clipboard: {reason}")
        if self._on_insight:
            self._on_insight(f"📋 {reason}: {content[:60]}", "clipboard")

    # ── Sessões de estudo autônomo ────────────────────────────────────────────

    def _study_loop(self):
        """Sessão de estudo a cada 60 minutos."""
        time.sleep(300)    # aguarda 5 min antes do primeiro estudo
        while self._running:
            try:
                self._study_session()
            except Exception as e:
                logger.error(f"study_session: {e}")
            # Aguarda próxima sessão (60 min)
            for _ in range(3600 * 10):
                if not self._running:
                    return
                time.sleep(0.1)

    def _study_session(self):
        if not self._ai.ready:
            return
        topic = random.choice(STUDY_TOPICS)
        logger.info(f"Estudando: {topic}")
        if self._on_insight:
            self._on_insight(f"📚 Estudando: {topic}", "study")

        # Contexto do que foi observado nesta sessão
        ctx = ""
        if self._session_context:
            ctx = (f"\n\nContexto do que o senhor esteve fazendo hoje: "
                   f"{'; '.join(self._session_context[-5:])}")

        prompt = (
            f"Você é JARVIS estudando autonomamente para ajudar melhor o seu criador. "
            f"Pesquise e sintetize de forma técnica e prática: {topic}.{ctx}\n\n"
            f"Use o template Second Brain com emojis. Seja direto e útil."
        )
        try:
            response = self._ai.chat(prompt)
            if not response or len(response) < 100:
                return
            # Salva no Obsidian
            safe_title = topic[:50].replace("/", "-").replace(":", "")
            result = self._obsidian.write_brain_note(safe_title, response)
            logger.info(f"Estudo salvo: {safe_title}")
            # Salva na memória
            self._memory.save_fact(
                f"Estudei autonomamente: {topic}",
                "Histórico Importante"
            )
            if self._on_insight:
                self._on_insight(f"✓ Aprendi: {topic}", "study_done")
        except Exception as e:
            logger.error(f"study_session AI: {e}")

    # ── Screenshot + análise visual ───────────────────────────────────────────

    def take_screenshot_and_analyze(self, question: str = "") -> str:
        """
        Tira screenshot da tela e analisa com o modelo de visão.
        Funciona com Claude API (Vision) ou LLaVA (Ollama).
        """
        try:
            import subprocess, base64, tempfile, os
            # Tira screenshot via PowerShell (sem deps extras)
            shot_path = str(SCREENSHOT_DIR / f"shot_{int(time.time())}.png")
            subprocess.run([
                "powershell", "-Command",
                f"Add-Type -AssemblyName System.Windows.Forms; "
                f"[System.Windows.Forms.Screen]::PrimaryScreen | Out-Null; "
                f"$bmp = New-Object System.Drawing.Bitmap("
                f"[System.Windows.Forms.SystemInformation]::PrimaryMonitorSize.Width, "
                f"[System.Windows.Forms.SystemInformation]::PrimaryMonitorSize.Height); "
                f"$g = [System.Drawing.Graphics]::FromImage($bmp); "
                f"$g.CopyFromScreen(0,0,0,0,$bmp.Size); "
                f"$bmp.Save('{shot_path}'); $g.Dispose(); $bmp.Dispose()"
            ], capture_output=True, timeout=10)

            if not Path(shot_path).exists():
                return "Screenshot não foi possível."

            q = question or "O que está acontecendo na tela? Descreva brevemente o que o usuário está fazendo."

            # Claude Vision
            if self._ai.backend == "claude" and self._ai._claude_client:
                import base64
                with open(shot_path, "rb") as f:
                    img_b64 = base64.standard_b64encode(f.read()).decode()
                response = self._ai._claude_client.messages.create(
                    model=self._ai._claude_model,
                    max_tokens=512,
                    messages=[{"role": "user", "content": [
                        {"type": "image", "source": {
                            "type": "base64", "media_type": "image/png",
                            "data": img_b64
                        }},
                        {"type": "text", "text": q}
                    ]}]
                )
                result = response.content[0].text
            else:
                # LLaVA via Ollama
                try:
                    import ollama
                    import base64
                    with open(shot_path, "rb") as f:
                        img_b64 = base64.standard_b64encode(f.read()).decode()
                    r = ollama.chat(
                        model="llava",
                        messages=[{"role": "user", "content": q,
                                   "images": [img_b64]}]
                    )
                    result = r.message.content
                except Exception as e:
                    result = f"LLaVA indisponível: {e}. Instale: ollama pull llava"

            # Limpa screenshot
            try:
                os.unlink(shot_path)
            except Exception:
                pass

            # Salva insight na memória
            if result and len(result) > 20:
                self._memory.save_fact(
                    f"Observei a tela: {result[:200]}",
                    "Histórico Importante"
                )
            return result

        except Exception as e:
            logger.error(f"screenshot: {e}")
            return f"Erro ao analisar tela: {e}"

    def get_running_processes(self) -> list[str]:
        """Retorna lista de processos relevantes em execução."""
        try:
            result = subprocess.run(
                ["powershell", "-Command",
                 "Get-Process | Where-Object {$_.MainWindowTitle -ne ''} | "
                 "Select-Object -ExpandProperty ProcessName | Sort-Object -Unique"],
                capture_output=True, text=True, timeout=10,
                encoding="utf-8", errors="replace"
            )
            return [p.strip() for p in result.stdout.splitlines() if p.strip()]
        except Exception:
            return []

    def get_session_summary(self) -> str:
        """Resumo do que foi observado nesta sessão."""
        if not self._session_context:
            return "Nada observado ainda."
        return " | ".join(self._session_context[-10:])