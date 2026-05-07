"""
Segundo cérebro do JARVIS.
Aprende com cada conversa, salva fatos no Obsidian e injeta contexto nas respostas.
"""
import datetime
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

VAULT      = Path(r"C:\Users\joaoa\OneDrive\cyber")
JARVIS_DIR = VAULT / "JARVIS"
MEMORY_FILE = JARVIS_DIR / "Memoria.md"
MAX_MEMORIES = 200  # linhas máximas antes de resumir


class JarvisMemory:
    def __init__(self):
        JARVIS_DIR.mkdir(parents=True, exist_ok=True)
        if not MEMORY_FILE.exists():
            MEMORY_FILE.write_text(
                "# Memória do JARVIS\n\n"
                "Este arquivo é atualizado automaticamente após cada conversa.\n\n"
                "## Fatos sobre o Senhor\n\n"
                "## Preferências\n\n"
                "## Histórico Importante\n\n",
                encoding="utf-8",
            )
        self._cache = ""
        self._load()

    def _load(self):
        try:
            self._cache = MEMORY_FILE.read_text(encoding="utf-8")
        except Exception as e:
            logger.error(f"Memory load: {e}")
            self._cache = ""

    def get_context(self) -> str:
        """Retorna as memórias como contexto para o JARVIS."""
        self._load()
        return self._cache if self._cache.strip() else "Nenhuma memória registrada ainda."

    def save_fact(self, fact: str, category: str = "Histórico Importante"):
        """Salva um fato novo na memória."""
        try:
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            content = MEMORY_FILE.read_text(encoding="utf-8")

            entry = f"- `{now}` {fact}\n"
            marker = f"## {category}"

            if marker in content:
                idx = content.index(marker) + len(marker)
                # encontra o próximo ## ou fim
                next_section = content.find("\n##", idx)
                insert_at = next_section if next_section != -1 else len(content)
                content = content[:insert_at] + "\n" + entry + content[insert_at:]
            else:
                content += f"\n## {category}\n\n{entry}"

            MEMORY_FILE.write_text(content, encoding="utf-8")
            self._cache = content
            self._trim_if_needed()
        except Exception as e:
            logger.error(f"Memory save: {e}")

    def save_preference(self, preference: str):
        self.save_fact(preference, "Preferências")

    def save_user_fact(self, fact: str):
        self.save_fact(fact, "Fatos sobre o Senhor")

    def extract_and_save(self, user_msg: str, ai_reply: str):
        """
        Analisa a conversa e decide se há algo importante para memorizar.
        Usa heurísticas simples (sem chamada extra ao Ollama para economizar).
        """
        combined = f"{user_msg} {ai_reply}".lower()

        # Preferências de música
        music_keywords = ["gosto de", "minha música", "meu artista", "favorito", "prefiro"]
        if any(k in combined for k in music_keywords):
            self.save_preference(f"Música mencionada: {user_msg[:100]}")

        # Agenda / compromissos
        agenda_keywords = ["reunião", "compromisso", "amanhã", "semana que vem", "às ", "agendei"]
        if any(k in combined for k in agenda_keywords):
            self.save_fact(f"Compromisso mencionado: {user_msg[:100]}", "Histórico Importante")

        # Nome / informações pessoais
        name_keywords = ["me chamo", "meu nome é", "sou o", "trabalho", "moro"]
        if any(k in combined for k in name_keywords):
            self.save_user_fact(user_msg[:150])

    def _trim_if_needed(self):
        """Remove memórias antigas se o arquivo crescer demais."""
        try:
            lines = MEMORY_FILE.read_text(encoding="utf-8").splitlines()
            if len(lines) > MAX_MEMORIES:
                # mantém o cabeçalho + últimas 150 linhas de cada seção
                trimmed = lines[:10] + ["", "*(memórias antigas removidas automaticamente)*", ""] + lines[-150:]
                MEMORY_FILE.write_text("\n".join(trimmed), encoding="utf-8")
        except Exception as e:
            logger.error(f"Memory trim: {e}")
