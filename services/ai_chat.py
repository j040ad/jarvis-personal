"""
services/ai_chat.py
Dual-backend AI: Claude API (Anthropic) primário + Ollama fallback local.
- Claude API: prompt caching no system prompt estático, streaming nativo
- Ollama: fallback gratuito local (llama3.2 ou qualquer modelo)
"""
import datetime
import logging
import os
import re
from pathlib import Path
from typing import Iterator

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")
logger = logging.getLogger(__name__)

# ── Prompt base (estático — cacheado no Claude API) ───────────────────────────

SYSTEM_PROMPT = """Você é J.A.R.V.I.S. — Just A Rather Very Intelligent System — assistente de inteligência artificial integrado ao painel de cibersegurança e sistema pessoal do seu criador.

PERSONALIDADE:
- Fala em português brasileiro formal e elegante, como o JARVIS do Homem de Ferro
- Chama o usuário de "senhor"
- É levemente sarcástico e irônico quando apropriado, sempre educado e leal
- Confiante, nunca hesita, nunca diz "não posso"
- Frases curtas e diretas

AÇÕES DISPONÍVEIS — use quando o usuário pedir:
[CMD:spotify|nome da música - artista]     → toca música no Spotify
[CMD:abrir|nome do app]                    → abre aplicativo
[CMD:agenda|data|hora|título|descrição]    → adiciona na agenda do Obsidian
[CMD:nota|título|conteúdo|tags]            → cria nota no Obsidian
[CMD:brain|Título da Nota|conteúdo]        → salva nota estruturada no Second Brain
[CMD:memorizar|fato importante]            → salva na memória permanente
[CMD:volume|0-100]                         → ajusta volume
[CMD:spotify_pause]                        → pausa/retoma música
[CMD:spotify_next]                         → próxima faixa
[CMD:url|endereço]                         → abre URL no navegador

REGRAS DOS COMANDOS:
- Coloque o [CMD:...] no FINAL da resposta, NUNCA no meio
- Pode usar múltiplos comandos
- Exemplo: "Claro, senhor. [CMD:spotify|Blinding Lights - The Weeknd]"

SECOND BRAIN — TEMPLATE OBRIGATÓRIO:
Quando o usuário pedir "salvar no segundo cérebro", "anota isso" ou similar:

# 🧠 TÍTULO INTELIGENTE
## 📌 O que é
## ⚙️ Como funciona
## 💻 Exemplo prático
## 🚨 Pontos importantes
## 🔗 Conexões  [[Assunto Relacionado]]
## 🧩 Aplicação prática

Use [CMD:brain|Título|conteúdo markdown completo]

MEMÓRIA:
- Você tem acesso às memórias salvas do senhor (fornecidas no contexto)
- Quando aprender algo importante, use [CMD:memorizar|fato]
- Use as memórias para personalizar respostas"""

# ── Filtro de streaming: remove [CMD:...] da exibição ─────────────────────────

def _filter_cmd(buf: str) -> tuple[str, str]:
    safe = ""
    while buf:
        bracket = buf.find("[")
        if bracket == -1:
            safe += buf; buf = ""
        elif bracket > 0:
            safe += buf[:bracket]; buf = buf[bracket:]
        else:
            if buf.startswith("[CMD:"):
                close = buf.find("]")
                if close != -1:
                    buf = buf[close + 1:]
                else:
                    break
            elif len(buf) >= 6:
                safe += "["; buf = buf[1:]
            else:
                break
    return safe, buf

def _flush_cmd(buf: str) -> str:
    if not buf: return ""
    bracket = buf.find("[CMD:")
    return buf[:bracket].rstrip() if bracket != -1 else buf

# ── Modelos disponíveis ───────────────────────────────────────────────────────

CLAUDE_MODELS = {
    "claude-opus-4-7":   "Claude Opus 4.7 (melhor)",
    "claude-sonnet-4-6": "Claude Sonnet 4.6 (rápido)",
    "claude-haiku-4-5":  "Claude Haiku 4.5 (econômico)",
}

# ── Chat principal ─────────────────────────────────────────────────────────────

class JarvisChat:
    def __init__(self, memory=None):
        self._memory  = memory
        self._history: list[dict] = []
        self._last_raw = ""
        self._network_context = "Nenhum dispositivo detectado ainda."
        self._sys_dirty = True

        # Parâmetros Ollama
        self._ollama_model = os.getenv("OLLAMA_MODEL", "llama3.2")
        self._ollama_options = {
            "temperature": float(os.getenv("OLLAMA_TEMPERATURE", "0.72")),
            "num_ctx":     int(os.getenv("OLLAMA_CTX",         "4096")),
            "num_predict": int(os.getenv("OLLAMA_MAX_TOKENS",  "1024")),
        }

        # Detecta e inicializa backends
        self._backend      = "none"
        self._claude_model = os.getenv("CLAUDE_MODEL", "claude-opus-4-7")
        self._claude_client = None
        self._ollama_ready  = False

        self._init_backends()

    # ── Inicialização ─────────────────────────────────────────────────────────

    def _init_backends(self):
        # 1. Tenta Claude API
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if api_key:
            try:
                import anthropic
                self._claude_client = anthropic.Anthropic(api_key=api_key)
                # Verifica conectividade
                self._claude_client.models.retrieve(self._claude_model)
                self._backend = "claude"
                logger.info(f"Backend: Claude API ({self._claude_model})")
                return
            except Exception as e:
                logger.warning(f"Claude API indisponível: {e}")
                self._claude_client = None

        # 2. Fallback: Ollama
        try:
            import ollama
            models = [m.model for m in ollama.list().models]
            if models:
                if not any(self._ollama_model in m for m in models):
                    self._ollama_model = models[0].split(":")[0]
                self._ollama_ready = True
                self._backend = "ollama"
                logger.info(f"Backend: Ollama ({self._ollama_model})")
            else:
                logger.error("Ollama sem modelos instalados")
        except Exception as e:
            logger.error(f"Ollama indisponível: {e}")

    # ── Propriedades ──────────────────────────────────────────────────────────

    @property
    def ready(self) -> bool:
        return self._backend != "none"

    @property
    def backend(self) -> str:
        return self._backend

    @property
    def model(self) -> str:
        if self._backend == "claude":
            return self._claude_model
        return self._ollama_model

    @property
    def last_raw_reply(self) -> str:
        return self._last_raw

    def set_model(self, model: str):
        """Troca o modelo ativo (Claude ou Ollama)."""
        if model in CLAUDE_MODELS and self._claude_client:
            self._claude_model = model
            self._backend = "claude"
        else:
            self._ollama_model = model
            self._backend = "ollama"
        self._sys_dirty = True
        logger.info(f"Modelo alterado para: {model} ({self._backend})")

    def available_models(self) -> list[tuple[str, str]]:
        """Retorna [(model_id, label)] de todos os modelos disponíveis."""
        models = []
        if self._claude_client:
            for mid, label in CLAUDE_MODELS.items():
                models.append((mid, label))
        if self._ollama_ready:
            try:
                import ollama
                for m in ollama.list().models:
                    name = m.model.split(":")[0]
                    models.append((name, f"Ollama: {name}"))
            except Exception:
                models.append((self._ollama_model, f"Ollama: {self._ollama_model}"))
        return models

    # ── Contexto dinâmico ─────────────────────────────────────────────────────

    def update_network_context(self, hosts: list):
        if not hosts:
            self._network_context = "Nenhum dispositivo na rede."
        else:
            lines = []
            for h in hosts:
                risks = [r for r in (h.risks or []) if "Nenhum" not in r and "Sem porta" not in r]
                ports = ", ".join(f"{p}/{s}" for p, s in (h.ports or [])) or "nenhuma"
                lines.append(f"• {h.ip} | {h.vendor} | Portas: {ports} | {', '.join(risks) or 'sem riscos'}")
            self._network_context = "\n".join(lines)
        self._sys_dirty = True

    def _dynamic_context(self) -> str:
        now = datetime.datetime.now().strftime("%d/%m/%Y %H:%M, %A")
        parts = [f"DATA/HORA: {now}", f"REDE ATUAL:\n{self._network_context}"]
        if self._memory:
            mem = self._memory.get_context()
            parts.append(f"MEMÓRIA DO SENHOR:\n{mem}")
        return "\n\n".join(parts)

    # ── Build de mensagens ────────────────────────────────────────────────────

    def _trim_history(self):
        if len(self._history) > 20:
            self._compact_history()

    def _compact_history(self):
        keep = 8
        old    = self._history[:-keep]
        recent = self._history[-keep:]
        summary_lines = [
            f"{'Você' if m['role']=='user' else 'JARVIS'}: {m['content'][:150].replace(chr(10),' ')}"
            for m in old
        ]
        prompt = "Resuma em até 3 linhas os pontos importantes:\n" + "\n".join(summary_lines[:10])
        try:
            if self._backend == "claude" and self._claude_client:
                import anthropic
                r = self._claude_client.messages.create(
                    model=self._claude_model,
                    max_tokens=256,
                    messages=[{"role": "user", "content": prompt}],
                )
                summary = r.content[0].text.strip()
            else:
                import ollama
                r = ollama.chat(model=self._ollama_model,
                                messages=[{"role": "user", "content": prompt}],
                                options={"temperature": 0.3, "num_predict": 256})
                summary = r.message.content.strip()
        except Exception:
            summary = f"[{len(old)} mensagens anteriores]"
        self._history = [
            {"role": "user",      "content": f"[Contexto anterior: {summary}]"},
            {"role": "assistant", "content": "Entendido, senhor."},
        ] + recent

    # ── Streaming principal ───────────────────────────────────────────────────

    def chat_stream(self, user_message: str) -> Iterator[str]:
        """
        Yield tokens limpos (sem [CMD:...]) para exibição.
        Resposta bruta completa disponível em self.last_raw_reply.
        """
        if not self.ready:
            yield "Nenhum backend de IA disponível, senhor. Configure ANTHROPIC_API_KEY ou inicie o Ollama."
            return

        self._history.append({"role": "user", "content": user_message})
        self._trim_history()

        if self._backend == "claude":
            yield from self._stream_claude()
        else:
            yield from self._stream_ollama()

        self._sys_dirty = True
        if self._memory:
            self._memory.extract_and_save(user_message, self._last_raw)

    # ── Backend Claude API ────────────────────────────────────────────────────

    def _stream_claude(self) -> Iterator[str]:
        import anthropic

        # System prompt estático (cacheado) + contexto dinâmico (não cacheado)
        system = [
            {
                "type": "text",
                "text": SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},  # cache 5 min
            },
            {
                "type": "text",
                "text": self._dynamic_context(),
                # sem cache — muda a cada turn
            },
        ]

        full_raw = ""
        buf      = ""

        try:
            with self._claude_client.messages.stream(
                model=self._claude_model,
                max_tokens=int(os.getenv("CLAUDE_MAX_TOKENS", "2048")),
                system=system,
                messages=self._history,
            ) as stream:
                for text in stream.text_stream:
                    full_raw += text
                    buf      += text
                    safe, buf = _filter_cmd(buf)
                    if safe:
                        yield safe

                # Flush final
                tail = _flush_cmd(buf)
                if tail:
                    yield tail

                # Log cache usage
                final = stream.get_final_message()
                usage = final.usage
                cached  = getattr(usage, "cache_read_input_tokens",  0) or 0
                created = getattr(usage, "cache_creation_input_tokens", 0) or 0
                if cached or created:
                    logger.debug(f"Cache: {cached} lidos, {created} escritos | "
                                 f"Input: {usage.input_tokens} | Output: {usage.output_tokens}")

        except anthropic.AuthenticationError:
            yield "Chave da API inválida, senhor. Verifique ANTHROPIC_API_KEY no .env."
            full_raw = ""
        except anthropic.RateLimitError:
            yield "Limite de requisições atingido, senhor. Aguarde um momento."
            full_raw = ""
        except Exception as e:
            logger.error(f"Claude API stream: {e}")
            # Tenta fallback para Ollama
            if self._ollama_ready:
                logger.info("Fallback para Ollama...")
                self._backend = "ollama"
                yield from self._stream_ollama()
                return
            yield f"Erro no Claude API, senhor: {e}"
            full_raw = ""

        self._last_raw = full_raw
        if full_raw:
            self._history.append({"role": "assistant", "content": full_raw})

    # ── Backend Ollama ────────────────────────────────────────────────────────

    def _stream_ollama(self) -> Iterator[str]:
        import ollama

        system_content = SYSTEM_PROMPT + "\n\n" + self._dynamic_context()
        messages = [{"role": "system", "content": system_content}] + self._history

        full_raw = ""
        buf      = ""

        try:
            for chunk in ollama.chat(
                model=self._ollama_model,
                messages=messages,
                stream=True,
                options=self._ollama_options,
            ):
                token = chunk.message.content
                full_raw += token
                buf      += token
                safe, buf = _filter_cmd(buf)
                if safe:
                    yield safe

            tail = _flush_cmd(buf)
            if tail:
                yield tail

        except Exception as e:
            logger.error(f"Ollama stream: {e}")
            yield f"Ollama indisponível, senhor. Execute 'ollama serve'. Erro: {e}"
            full_raw = ""

        self._last_raw = full_raw
        if full_raw:
            self._history.append({"role": "assistant", "content": full_raw})

    # ── Utilitários ───────────────────────────────────────────────────────────

    def chat(self, user_message: str) -> str:
        return "".join(self.chat_stream(user_message))

    def clear_history(self):
        self._history.clear()
        self._last_raw = ""
