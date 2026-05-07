"""
Controle do PC pelo JARVIS.
Spotify, abrir apps, volume, agenda, notas e mais.
"""
import ctypes
import logging
import os
import re
import subprocess
import webbrowser
from pathlib import Path
import datetime

logger = logging.getLogger(__name__)

# ── Volume (Windows Core Audio via ctypes) ────────────────────────────────────
def set_volume(level: int):
    """Define volume do sistema (0–100)."""
    try:
        level = max(0, min(100, level))
        # Usa nircmd se disponível, senão PowerShell
        result = subprocess.run(
            ["powershell", "-c",
             f"$vol = New-Object -ComObject WScript.Shell; "
             f"for($i=0;$i -lt 50;$i++){{$vol.SendKeys([char]174)}}; "
             f"for($i=0;$i -lt {level//2};$i++){{$vol.SendKeys([char]175)}}"],
            capture_output=True, timeout=5
        )
        return result.returncode == 0
    except Exception as e:
        logger.error(f"set_volume: {e}")
        return False


# ── Spotify ───────────────────────────────────────────────────────────────────
def spotify_play(query: str) -> str:
    """Abre o Spotify e busca a música. Retorna mensagem de status."""
    try:
        uri = f"spotify:search:{query}"
        os.startfile(uri)
        return f"Buscando '{query}' no Spotify, senhor."
    except Exception:
        # Fallback: YouTube no navegador
        url = f"https://www.youtube.com/results?search_query={query.replace(' ', '+')}"
        webbrowser.open(url)
        return f"Spotify não encontrado. Abrindo '{query}' no YouTube, senhor."


def spotify_pause():
    """Pausa/retoma o Spotify via tecla de mídia."""
    _send_media_key(0xB3)  # VK_MEDIA_PLAY_PAUSE
    return "Reprodução pausada, senhor."


def spotify_next():
    _send_media_key(0xB0)  # VK_MEDIA_NEXT_TRACK
    return "Próxima faixa, senhor."


def spotify_prev():
    _send_media_key(0xB1)  # VK_MEDIA_PREV_TRACK
    return "Faixa anterior, senhor."


def _send_media_key(vk: int):
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)


# ── Abrir aplicativos ─────────────────────────────────────────────────────────
APP_MAP = {
    "spotify":     "spotify",
    "chrome":      "chrome",
    "firefox":     "firefox",
    "notepad":     "notepad",
    "calculadora": "calc",
    "calc":        "calc",
    "explorador":  "explorer",
    "explorer":    "explorer",
    "word":        "winword",
    "excel":       "excel",
    "vscode":      "code",
    "terminal":    "wt",
    "cmd":         "cmd",
}

def open_app(name: str) -> str:
    name_lower = name.lower().strip()
    cmd = APP_MAP.get(name_lower, name_lower)
    try:
        subprocess.Popen(cmd, shell=True)
        return f"Abrindo {name}, senhor."
    except Exception as e:
        logger.error(f"open_app '{name}': {e}")
        return f"Não consegui abrir {name}, senhor."


# ── Agenda no Obsidian ────────────────────────────────────────────────────────
VAULT       = Path(r"C:\Users\joaoa\OneDrive\cyber")
AGENDA_DIR  = VAULT / "JARVIS" / "Agenda"

def create_agenda(date_str: str, time_str: str, title: str, desc: str = "") -> str:
    """Cria entrada de agenda no Obsidian."""
    try:
        AGENDA_DIR.mkdir(parents=True, exist_ok=True)

        # Resolve "amanhã", "hoje", datas relativas
        today = datetime.date.today()
        if "amanhã" in date_str.lower():
            date = today + datetime.timedelta(days=1)
        elif "hoje" in date_str.lower():
            date = today
        else:
            try:
                date = datetime.date.fromisoformat(date_str)
            except ValueError:
                date = today

        note = AGENDA_DIR / f"{date.isoformat()}.md"
        header = f"# Agenda — {date.isoformat()}\n\n" if not note.exists() else ""
        entry = f"- [ ] `{time_str}` **{title}**{' — ' + desc if desc else ''}\n"

        with open(note, "a", encoding="utf-8") as f:
            f.write(header + entry)

        return f"Agenda criada: {title} em {date.isoformat()} às {time_str}, senhor."
    except Exception as e:
        logger.error(f"create_agenda: {e}")
        return f"Erro ao criar agenda: {e}"


def create_note(title: str, content: str, tags: str = "") -> str:
    """Cria nota livre no Obsidian."""
    try:
        notes_dir = VAULT / "JARVIS" / "Notas"
        notes_dir.mkdir(parents=True, exist_ok=True)
        safe_title = re.sub(r'[\\/*?:"<>|]', "", title)
        note = notes_dir / f"{safe_title}.md"
        tag_line = f"\n\n---\n{tags}" if tags else ""
        note.write_text(f"# {title}\n\n{content}{tag_line}\n", encoding="utf-8")
        return f"Nota '{title}' criada no Obsidian, senhor."
    except Exception as e:
        logger.error(f"create_note: {e}")
        return f"Erro ao criar nota: {e}"


def create_brain_note(title: str, content: str) -> str:
    """Salva nota estruturada Second Brain em VAULT/JARVIS/Brain/."""
    try:
        brain_dir = VAULT / "JARVIS" / "Brain"
        brain_dir.mkdir(parents=True, exist_ok=True)
        safe_title = re.sub(r'[\\/*?:"<>|]', "", title)
        note_path  = brain_dir / f"{safe_title}.md"
        # Adiciona frontmatter com data de criação
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        frontmatter = f"---\ncriado: {now}\ntags: brain\n---\n\n"
        note_path.write_text(frontmatter + content + "\n", encoding="utf-8")
        return f"Second Brain atualizado: '{title}' salvo em Brain/, senhor."
    except Exception as e:
        logger.error(f"create_brain_note: {e}")
        return f"Erro ao salvar no Brain: {e}"


# ── Parser de comandos do JARVIS ──────────────────────────────────────────────
TOOL_PATTERN = re.compile(r"\[CMD:([^\]]+)\]")

def parse_and_execute(response: str, memory=None, obsidian=None) -> tuple[str, list[str]]:
    """
    Extrai e executa comandos [CMD:...] da resposta do JARVIS.
    Retorna (texto_limpo, lista_de_resultados).
    """
    tools_found = TOOL_PATTERN.findall(response)
    clean_text  = TOOL_PATTERN.sub("", response).strip()
    results = []

    for tool_call in tools_found:
        # Brain usa split limitado para preservar conteúdo Markdown com pipes
        if tool_call.lower().startswith("brain|"):
            raw_parts = tool_call.split("|", 2)
            parts  = [p.strip() for p in raw_parts]
        else:
            parts = [p.strip() for p in tool_call.split("|")]
        action = parts[0].lower()
        params = parts[1:] if len(parts) > 1 else []

        if action == "spotify":
            results.append(spotify_play(params[0] if params else ""))

        elif action == "spotify_pause":
            results.append(spotify_pause())

        elif action == "spotify_next":
            results.append(spotify_next())

        elif action == "spotify_prev":
            results.append(spotify_prev())

        elif action == "abrir":
            results.append(open_app(params[0] if params else ""))

        elif action == "agenda":
            date  = params[0] if len(params) > 0 else "hoje"
            time  = params[1] if len(params) > 1 else "00:00"
            title = params[2] if len(params) > 2 else "Compromisso"
            desc  = params[3] if len(params) > 3 else ""
            results.append(create_agenda(date, time, title, desc))

        elif action == "nota":
            title   = params[0] if len(params) > 0 else "Nota"
            content = params[1] if len(params) > 1 else ""
            tags    = params[2] if len(params) > 2 else ""
            results.append(create_note(title, content, tags))

        elif action == "brain":
            title   = params[0] if len(params) > 0 else "Nota"
            content = params[1] if len(params) > 1 else ""
            if obsidian:
                results.append(obsidian.write_brain_note(title, content))
            else:
                results.append(create_brain_note(title, content))

        elif action == "memorizar" and memory:
            fact = params[0] if params else ""
            if fact:
                memory.save_fact(fact)
                results.append(f"Memorizado: {fact}")

        elif action == "volume":
            level = int(params[0]) if params else 50
            set_volume(level)
            results.append(f"Volume ajustado para {level}%, senhor.")

        elif action == "url":
            url = params[0] if params else ""
            if url:
                webbrowser.open(url)
                results.append(f"Abrindo {url} no navegador, senhor.")

    return clean_text, results
