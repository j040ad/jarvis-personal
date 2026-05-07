"""
ui/jarvis_window.py
JARVIS pessoal — IA sempre ativa, aprende observando o PC.
Motor de voz com stream único e calibração em 2 fases (silêncio + fala).
"""
import datetime
import logging
import math
import threading
from pathlib import Path
from threading import Thread

import tkinter as tk
from tkinter import ttk

from services.ai_chat         import JarvisChat
from services.tts_engine      import TTSEngine, VOICE_KEYS
from services.memory          import JarvisMemory
from services.pc_control      import parse_and_execute
from services.obsidian_writer import ObsidianWriter
from services.voice_engine    import VoiceEngine, HAS_VOICE, list_input_devices, loopback_test
from services.jarvis_learner  import JarvisLearner
from services.updater         import AutoUpdater
from ui.update_popup          import show_update_popup

logger = logging.getLogger(__name__)

# Paleta cyberpunk
BG   = "#030810"
BG2  = "#060f1e"
CYAN = "#00d4ff"
CS   = "#00eeff"
DIM  = "#1e3a4a"
DIM2 = "#0a1428"
RED  = "#ff2d6b"
WARN = "#ff8800"
TEXT = "#a0c8d8"


class JarvisApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("J.A.R.V.I.S.")
        self.root.geometry("960x700")
        self.root.configure(bg=BG)
        self.root.resizable(True, True)

        # ── Serviços ──────────────────────────────────────────────────────────
        self.memory   = JarvisMemory()
        self.ai       = JarvisChat(memory=self.memory)
        self.tts      = TTSEngine()
        self.obsidian = ObsidianWriter()
        self.voice    = VoiceEngine()   # stream único para tudo

        # Learner — observa PC e estuda autonomamente
        self.learner = JarvisLearner(
            ai=self.ai, memory=self.memory, obsidian=self.obsidian
        )
        self.learner.set_on_insight(self._on_insight)

        # Estado da UI
        self._wave_phase  = 0.0
        self._wave_amp    = 0.0
        self._speaking    = False
        self._calibrating = False
        self._voice_on    = False

        # ── UI ────────────────────────────────────────────────────────────────
        self._build_ui()
        self._tick_clock()
        self._tick_wave()
        self._tick_mic()

        # Inicialização assíncrona (não bloqueia UI)
        self.root.after(600,  self._init_voice)
        self.root.after(2000, self._greet)
        self.root.after(3000, self.learner.start)

        # Auto-updater
        self._updater = AutoUpdater(on_update_available=self._on_update_available)
        self.root.after(5000, self._updater.start)

        # Barge-in: JARVIS para quando o usuário fala
        self.tts.set_on_interrupted(self._on_barge_in)

    # ── Construção da UI ──────────────────────────────────────────────────────

    def _build_ui(self):
        # Header
        hdr = tk.Frame(self.root, bg=BG2, height=50)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)
        tk.Frame(self.root, bg=CYAN, height=1).pack(fill="x")

        tk.Label(hdr, text="◈  J.A.R.V.I.S.", bg=BG2, fg=CYAN,
                 font=("Consolas", 15, "bold")).pack(side="left", padx=16, pady=10)

        backend = self.ai.backend
        b_color = CYAN if backend == "claude" else WARN
        b_text  = f"☁ Claude — {self.ai.model}" if backend == "claude" else f"🦙 {self.ai.model}"
        tk.Label(hdr, text=b_text, bg=BG2, fg=b_color,
                 font=("Consolas", 8)).pack(side="left", padx=8)

        self._clock_lbl = tk.Label(hdr, text="", bg=BG2, fg=CS,
                                    font=("Consolas", 12, "bold"))
        self._clock_lbl.pack(side="right", padx=16)

        # Waveform / nível de mic
        self._wave_c = tk.Canvas(self.root, bg=BG, height=140, highlightthickness=0)
        self._wave_c.pack(fill="x", padx=0, pady=(4, 0))

        # Status de voz
        self._status_lbl = tk.Label(self.root, text="INICIANDO",
                                     bg=BG, fg=DIM, font=("Consolas", 8))
        self._status_lbl.pack()

        # Indicador de aprendizado
        self._learn_lbl = tk.Label(self.root, text="",
                                    bg=BG, fg=DIM, font=("Consolas", 7))
        self._learn_lbl.pack()

        # Chat
        chat_outer = tk.Frame(self.root, bg=DIM, padx=1, pady=1)
        chat_outer.pack(fill="both", expand=True, padx=12, pady=6)
        chat_inner = tk.Frame(chat_outer, bg=BG)
        chat_inner.pack(fill="both", expand=True)

        self._chat = tk.Text(chat_inner, bg=BG, fg=TEXT,
                              font=("Consolas", 10), state="disabled",
                              wrap="word", relief="flat")
        csb = ttk.Scrollbar(chat_inner, orient="vertical", command=self._chat.yview)
        self._chat.configure(yscrollcommand=csb.set)
        self._chat.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        csb.pack(side="right", fill="y")

        self._chat.tag_configure("you",    foreground="#58a6ff", font=("Consolas", 10, "bold"))
        self._chat.tag_configure("jarvis", foreground=CYAN)
        self._chat.tag_configure("sys",    foreground=DIM,  font=("Consolas", 8, "italic"))
        self._chat.tag_configure("action", foreground=WARN, font=("Consolas", 9))
        self._chat.tag_configure("learn",  foreground="#bf7fff", font=("Consolas", 8))

        # Input
        inp = tk.Frame(self.root, bg=BG, pady=4)
        inp.pack(fill="x", padx=12)

        self._entry = tk.Entry(inp, bg=DIM2, fg=TEXT, insertbackground=CYAN,
                                font=("Consolas", 11), relief="flat")
        self._entry.pack(side="left", fill="x", expand=True, ipady=7, padx=(0, 6))
        self._entry.bind("<Return>", lambda _: self._send(self._entry.get()))

        tk.Button(inp, text="Enviar", command=lambda: self._send(self._entry.get()),
                  bg=CYAN, fg=BG, font=("Consolas", 9, "bold"),
                  relief="flat", padx=12).pack(side="left")

        # Controles
        ctrl = tk.Frame(self.root, bg=BG, pady=3)
        ctrl.pack(fill="x", padx=12)

        self._voice_btn = tk.Button(ctrl, text="🎤 VOZ OFF",
                                     command=self._toggle_voice,
                                     bg=DIM2, fg=DIM, font=("Consolas", 8),
                                     relief="flat", padx=10)
        self._voice_btn.pack(side="left", padx=3)

        tk.Button(ctrl, text="🔧 Calibrar",
                  command=self._start_calibration,
                  bg=DIM2, fg=WARN, font=("Consolas", 8),
                  relief="flat", padx=10).pack(side="left", padx=3)

        tk.Button(ctrl, text="🎚 Microfone",
                  command=self._open_mic_settings,
                  bg=DIM2, fg=CYAN, font=("Consolas", 8),
                  relief="flat", padx=10).pack(side="left", padx=3)

        tk.Button(ctrl, text="👁 Ver tela",
                  command=self._see_screen,
                  bg=DIM2, fg=CS, font=("Consolas", 8),
                  relief="flat", padx=10).pack(side="left", padx=3)

        tk.Button(ctrl, text="📚 Estudar agora",
                  command=self._study_now,
                  bg=DIM2, fg="#bf7fff", font=("Consolas", 8),
                  relief="flat", padx=10).pack(side="left", padx=3)

        # Voz TTS
        tk.Label(ctrl, text="  Voz:", bg=BG, fg=DIM,
                 font=("Consolas", 8)).pack(side="left", padx=(10, 2))
        self._voice_var = tk.StringVar(value=self.tts.voice_key)
        vc = ttk.Combobox(ctrl, textvariable=self._voice_var,
                           values=VOICE_KEYS, state="readonly", width=16,
                           font=("Consolas", 8))
        vc.pack(side="left")
        vc.bind("<<ComboboxSelected>>", lambda _: (
            self.tts.set_voice(self._voice_var.get()),
            self.tts.speak("Voz alterada, senhor.")
        ))

        tk.Button(ctrl, text="🛡 Cyber →",
                  command=self._open_cyber,
                  bg=DIM2, fg=CYAN, font=("Consolas", 8, "bold"),
                  relief="flat", padx=8).pack(side="right", padx=3)

        tk.Button(ctrl, text="🗑 Limpar",
                  command=self._clear,
                  bg=DIM2, fg=DIM, font=("Consolas", 8),
                  relief="flat", padx=8).pack(side="right", padx=3)

        # Indicator de mic
        self._mic_lbl = tk.Label(self.root, text="",
                                  bg=BG, fg=DIM, font=("Consolas", 7))
        self._mic_lbl.pack(pady=(0, 4))

    # ── Inicialização de voz ──────────────────────────────────────────────────

    def _init_voice(self):
        if not HAS_VOICE:
            self._write("sys", "⚠ Voz indisponível. pip install sounddevice SpeechRecognition\n")
            return
        ok = self.voice.start()
        if ok:
            self._write("sys", f"🎙 Microfone pronto. Threshold atual: {self.voice.threshold}\n")
            self._write("sys", "Clique 🔧 Calibrar para ajustar ao seu microfone, depois 🎤 VOZ ON.\n")
            # Liga barge-in usando o mesmo VoiceEngine
            self.tts.set_bargein(True)
            # Conecta energia do VoiceEngine ao MicMonitor do TTS
            self.voice._on_energy = self._on_mic_energy
        else:
            self._write("sys", "⚠ Falha ao iniciar microfone.\n")

    def _on_mic_energy(self, raw, smooth, threshold):
        """Recebe energia do microfone em tempo real para barge-in."""
        # Atualiza MicMonitor do TTSEngine para o barge-in funcionar
        self.tts._mic._energy  = raw
        self.tts._mic._smooth  = smooth
        self.tts._mic._threshold = int(threshold * 1.8)   # barge-in precisa de mais
        self.tts._mic._active  = True

    # ── Calibração em 2 fases ─────────────────────────────────────────────────

    def _start_calibration(self):
        if not HAS_VOICE or not self.voice.active:
            self._write("sys", "⚠ Inicie o microfone primeiro.\n")
            return
        if self._calibrating:
            return
        self._calibrating = True
        self._voice_btn.config(state="disabled")
        Thread(target=self._calibrate_thread, daemon=True).start()

    def _calibrate_thread(self):
        def _status(msg, col):
            self.root.after(0, self._set_status, msg, col)

        t = self.voice.calibrate(on_status=_status)

        def _done():
            self._calibrating = False
            self._voice_btn.config(state="normal")
            self._write("sys", f"✓ Calibrado: threshold={t} | "
                        f"Energia ambiente: {self.voice.smooth:.1f}\n")
            self.tts.speak("Calibrado. Agora ative a voz, senhor.")
        self.root.after(0, _done)

    # ── Toggle voz ────────────────────────────────────────────────────────────

    def _toggle_voice(self):
        if not HAS_VOICE:
            self._write("sys", "sounddevice / SpeechRecognition não instalados.\n")
            return
        if not self.voice.active:
            self._write("sys", "Inicialize o microfone primeiro.\n")
            return
        if self._voice_on:
            self.voice.stop_listening()
            self._voice_on = False
            self._voice_btn.config(text="🎤 VOZ OFF", fg=DIM)
            self._set_status("voz desligada", DIM)
        else:
            self.voice.start_listening(
                on_speech=lambda t: self.root.after(0, self._on_voice, t),
                on_status=lambda msg, col: self.root.after(0, self._set_status, msg, col)
            )
            self._voice_on = True
            self._voice_btn.config(text="🎤 VOZ ON", fg=CYAN)

    def _on_voice(self, text: str):
        self._set_status(f'"{text}"', CS)
        self._send(text, from_voice=True)

    def _on_barge_in(self):
        self._speaking = False
        self._set_status("te ouvindo...", CYAN)

    # ── Chat ──────────────────────────────────────────────────────────────────

    def _send(self, text: str, from_voice: bool = False):
        text = text.strip()
        if not text:
            return
        self._entry.delete(0, tk.END)
        # Comandos rápidos
        if text.lower() in ("ver tela", "o que tem na tela"):
            self._see_screen()
            return
        if text.lower() in ("estudar", "estuda agora"):
            self._study_now()
            return
        self._write("you", f"\nVocê: {text}\n")
        Thread(target=self._respond, args=(text, from_voice), daemon=True).start()

    def _respond(self, text: str, from_voice: bool):
        self._speaking = True
        self.root.after(0, self._set_status, "pensando...", WARN)

        full = ""
        first = True
        for token in self.ai.chat_stream(text):
            full += token
            if first:
                self.root.after(0, self._write, "jarvis", "\nJARVIS: ")
                first = False
            self.root.after(0, self._write, "jarvis", token)

        self.root.after(0, self._write, "jarvis", "\n")

        # Executa comandos [CMD:...]
        raw     = self.ai.last_raw_reply
        clean, results = parse_and_execute(raw, self.memory, self.obsidian)
        for r in results:
            self.root.after(0, self._write, "action", f"  ↳ {r}\n")

        self.obsidian.log_chat(text, raw)

        speak = full.strip() or clean.strip()
        if speak:
            self.tts.speak(speak)

        self._speaking = False
        if self._voice_on:
            self.root.after(0, self._set_status, "ouvindo", CYAN)
        else:
            self.root.after(0, self._set_status, "pronto", DIM)

    # ── PC Watch / Estudo ─────────────────────────────────────────────────────

    def _see_screen(self):
        self._write("sys", "📸 Analisando tela...\n")
        self._set_status("analisando tela...", CS)
        def _run():
            result = self.learner.take_screenshot_and_analyze()
            self.root.after(0, self._write, "jarvis", f"\nJARVIS: {result}\n")
            self.root.after(0, self.tts.speak, result[:300])
            self.root.after(0, self._set_status, "pronto", DIM)
        Thread(target=_run, daemon=True).start()

    def _study_now(self):
        self._write("sys", "📚 Iniciando sessão de estudo...\n")
        Thread(target=self.learner._study_session, daemon=True).start()

    def _on_update_available(self, sha: str, message: str, count: int):
        self.root.after(0, lambda: show_update_popup(
            self.root, sha, message, count,
            on_apply=lambda ok, msg: self._write(
                "sys", f"{'✓' if ok else '✗'} Update: {msg}\n"
            )
        ))
        self._write("learn", f"⬆ Update disponível: {count} commit(s) — {message}\n")

    def _on_insight(self, msg: str, kind: str):
        """Recebe insights do learner."""
        self.root.after(0, self._learn_lbl.config, {"text": msg[:80]})
        if kind in ("study_done",):
            self.root.after(0, self._write, "learn", f"🧠 {msg}\n")

    # ── Animações ─────────────────────────────────────────────────────────────

    def _tick_clock(self):
        self._clock_lbl.config(text=datetime.datetime.now().strftime("%H:%M:%S"))
        self.root.after(1000, self._tick_clock)

    def _tick_mic(self):
        if self.voice.active:
            e   = self.voice.smooth
            thr = self.voice.threshold
            pct = min(100, int(e / max(thr, 0.1) * 100))
            col = RED if e > thr else (CYAN if pct > 20 else DIM)
            self._mic_lbl.config(
                text=f"🎙 {pct}% | energy:{e:.1f} thr:{thr}",
                fg=col
            )
        self.root.after(100, self._tick_mic)

    def _tick_wave(self):
        c = self._wave_c
        c.delete("all")
        c.update_idletasks()
        W, H = c.winfo_width(), c.winfo_height()
        if W < 20 or H < 20:
            self.root.after(40, self._tick_wave)
            return

        cx, cy = W // 2, H // 2
        e     = self.voice.smooth if self.voice.active else 0
        thr   = max(self.voice.threshold, 0.1)
        ratio = min(1.0, e / thr)
        is_v  = e > thr

        # Barras de nível
        n = 40
        for i in range(n):
            x = W / n * i + 2
            ph = self._wave_phase + i * 0.35
            base = math.sin(ph) * 0.3 + 0.5
            voice_h = ratio * (0.5 + 0.5 * math.sin(ph * 2))
            bar_h = max(3, int(H * 0.07 * base + H * 0.55 * voice_h))
            col = RED if is_v else (CYAN if ratio > 0.12 else DIM2)
            bw  = max(2, int(W / n) - 2)
            c.create_rectangle(x, cy - bar_h // 2, x + bw, cy + bar_h // 2,
                               fill=col, outline="")

        # Threshold line
        c.create_line(0, cy, W, cy, fill=DIM, width=1, dash=(3, 8))

        # Waveform radial
        if self._speaking or ratio > 0.15:
            if self._speaking:
                self._wave_amp = min(1.0, self._wave_amp + 0.08)
            else:
                self._wave_amp = max(0.0, self._wave_amp - 0.04)
                self._wave_amp = max(self._wave_amp, ratio * 0.5)
            self._wave_phase += 0.14
            r  = min(cx, cy) // 2
            pts = []
            for i in range(121):
                a = 2 * math.pi * i / 120
                w = (math.sin(a * 4 + self._wave_phase) * 0.5 +
                     math.sin(a * 9 - self._wave_phase * 1.3) * 0.3)
                pts.extend([cx + (r + w * r * 0.4 * self._wave_amp) * math.cos(a),
                             cy + (r + w * r * 0.4 * self._wave_amp) * math.sin(a)])
            if len(pts) >= 4:
                c.create_line(*pts, fill=RED if is_v else CYAN,
                              width=2, smooth=True)
        else:
            self._wave_amp   = max(0.0, self._wave_amp - 0.02)
            self._wave_phase += 0.03

        # Texto central
        txt = "FALANDO" if self._speaking else ("SUA VOZ" if is_v else
               "OUVINDO" if self._voice_on else "OFF")
        col = RED if is_v else (WARN if self._speaking else (CYAN if self._voice_on else DIM))
        c.create_text(cx, cy, text=txt, fill=col, font=("Consolas", 8, "bold"))

        self.root.after(40, self._tick_wave)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _write(self, tag: str, text: str):
        self._chat.config(state="normal")
        self._chat.insert(tk.END, text, tag)
        self._chat.see(tk.END)
        self._chat.config(state="disabled")

    def _set_status(self, msg: str, color: str = DIM):
        self._status_lbl.config(text=msg.upper(), fg=color)

    def _clear(self):
        self.ai.clear_history()
        self._chat.config(state="normal")
        self._chat.delete("1.0", tk.END)
        self._chat.config(state="disabled")
        self._write("sys", "[ Histórico limpo ]\n")

    def _greet(self):
        h   = datetime.datetime.now().hour
        sdt = "Bom dia" if h < 12 else "Boa tarde" if h < 18 else "Boa noite"
        bk  = "Claude" if self.ai.backend == "claude" else "Ollama"
        msg = (f"{sdt}, senhor. JARVIS online via {bk}. "
               f"Clique 🔧 Calibrar e depois 🎤 VOZ ON para ativar a voz. "
               f"Estou monitorando seu PC e estudando autonomamente.")
        self._write("sys", f"[ {msg} ]\n")
        self.tts.speak(f"{sdt}, senhor.")

    def _open_mic_settings(self):
        """Popup de seleção de microfone com teste de loopback."""
        dlg = tk.Toplevel(self.root)
        dlg.title("🎚 Configuração de Microfone")
        dlg.configure(bg=BG)
        dlg.geometry("560x480")
        dlg.grab_set()

        # Título
        tk.Label(dlg, text="[ SELEÇÃO DE MICROFONE ]",
                 bg=BG, fg=CYAN, font=("Consolas", 11, "bold")).pack(pady=(14, 6))
        tk.Frame(dlg, bg=CYAN, height=1).pack(fill="x", padx=16)

        # Lista de dispositivos
        devices = list_input_devices()
        if not devices:
            tk.Label(dlg, text="Nenhum microfone encontrado.",
                     bg=BG, fg=RED, font=("Consolas", 10)).pack(pady=20)
            return

        dev_names = [f"[{d['index']}] {d['name'][:45]}" for d in devices]
        dev_indices = [d["index"] for d in devices]

        tk.Label(dlg, text="Microfones disponíveis:", bg=BG, fg=TEXT,
                 font=("Consolas", 9)).pack(anchor="w", padx=16, pady=(10, 2))

        listbox = tk.Listbox(dlg, bg=DIM2, fg=TEXT, selectbackground=CYAN,
                             selectforeground=BG, font=("Consolas", 9),
                             relief="flat", height=8)
        listbox.pack(fill="x", padx=16)
        for name in dev_names:
            listbox.insert(tk.END, name)

        # Seleciona o atual
        current = self.voice._device_index
        if current is not None and current in dev_indices:
            listbox.selection_set(dev_indices.index(current))
            listbox.see(dev_indices.index(current))
        else:
            listbox.selection_set(0)

        # Nível de áudio ao vivo
        tk.Label(dlg, text="Nível ao vivo:", bg=BG, fg=DIM,
                 font=("Consolas", 8)).pack(anchor="w", padx=16, pady=(10, 0))

        level_frame = tk.Frame(dlg, bg=DIM2, height=24)
        level_frame.pack(fill="x", padx=16, pady=2)
        level_frame.pack_propagate(False)
        level_bar = tk.Frame(level_frame, bg=CYAN, width=0, height=24)
        level_bar.place(x=0, y=0, height=24)
        level_lbl = tk.Label(level_frame, text="0%", bg=DIM2, fg=DIM,
                             font=("Consolas", 8))
        level_lbl.place(relx=0.98, rely=0.5, anchor="e")

        self._mic_preview_running = False

        def _start_preview():
            """Mostra nível do microfone selecionado em tempo real."""
            sel = listbox.curselection()
            if not sel:
                return
            dev_idx = dev_indices[sel[0]]
            self._mic_preview_running = True

            def _loop():
                try:
                    import sounddevice as sd
                    import numpy as np

                    def _cb(indata, *_):
                        e = float(np.abs(indata).mean())
                        # Threshold estimado do VoiceEngine
                        thr = max(self.voice.threshold, 1)
                        pct = min(100, int(e / thr * 100))
                        col = RED if pct > 80 else (WARN if pct > 40 else CYAN)

                        def _upd():
                            if not dlg.winfo_exists():
                                return
                            level_frame.update_idletasks()
                            w = int(level_frame.winfo_width() * pct / 100)
                            level_bar.place(x=0, y=0, width=max(0, w), height=24)
                            level_bar.configure(bg=col)
                            level_lbl.configure(text=f"{pct}%  e:{e:.0f}")
                        try:
                            dlg.after(0, _upd)
                        except Exception:
                            pass

                    with sd.InputStream(device=dev_idx, channels=1,
                                        dtype="int16", blocksize=512,
                                        callback=_cb):
                        while self._mic_preview_running and dlg.winfo_exists():
                            import time; time.sleep(0.1)
                except Exception as err:
                    try:
                        dlg.after(0, result_lbl.config,
                                  {"text": f"Erro: {err}", "fg": RED})
                    except Exception:
                        pass

            Thread(target=_loop, daemon=True).start()

        def _stop_preview():
            self._mic_preview_running = False

        # Botões de ação
        btn_f = tk.Frame(dlg, bg=BG)
        btn_f.pack(fill="x", padx=16, pady=8)

        tk.Button(btn_f, text="▶ Preview ao vivo",
                  command=_start_preview,
                  bg=DIM2, fg=CYAN, font=("Consolas", 8),
                  relief="flat", padx=10).pack(side="left", padx=3)

        tk.Button(btn_f, text="⏹ Parar preview",
                  command=_stop_preview,
                  bg=DIM2, fg=DIM, font=("Consolas", 8),
                  relief="flat", padx=10).pack(side="left", padx=3)

        # Teste de loopback
        tk.Frame(dlg, bg=DIM, height=1).pack(fill="x", padx=16, pady=(4, 0))

        test_f = tk.Frame(dlg, bg=BG)
        test_f.pack(fill="x", padx=16, pady=6)

        result_lbl = tk.Label(test_f, text="", bg=BG, fg=DIM,
                              font=("Consolas", 8))
        result_lbl.pack(side="right")

        def _loopback():
            sel = listbox.curselection()
            if not sel:
                return
            dev_idx = dev_indices[sel[0]]
            _stop_preview()
            result_lbl.config(text="⏺ Gravando 3s... fale agora!", fg=WARN)
            loopback_btn.config(state="disabled")

            def _run():
                ok, msg = loopback_test(
                    device_index=dev_idx,
                    duration=3.0,
                    on_level=lambda e: dlg.after(0, lambda ev=e: _cb_level(ev))
                )
                col = CYAN if ok else RED
                prefix = "✓" if ok else "✗"
                def _done():
                    result_lbl.config(text=f"{prefix} {msg}", fg=col)
                    loopback_btn.config(state="normal")
                dlg.after(0, _done)

            def _cb_level(energy):
                thr = max(self.voice.threshold, 1)
                pct = min(100, int(energy / thr * 100))
                w   = int(level_frame.winfo_width() * pct / 100)
                col = RED if pct > 80 else (WARN if pct > 40 else CYAN)
                level_bar.place(x=0, y=0, width=max(0, w), height=24)
                level_bar.configure(bg=col)
                level_lbl.configure(text=f"{pct}%  e:{energy:.0f}")

            Thread(target=_run, daemon=True).start()

        loopback_btn = tk.Button(test_f, text="🔁 Teste de Loopback (grava 3s e reproduz)",
                                  command=_loopback,
                                  bg="#001e35", fg=CYAN,
                                  font=("Consolas", 8, "bold"),
                                  relief="flat", padx=12)
        loopback_btn.pack(side="left")

        # Confirmar seleção
        tk.Frame(dlg, bg=DIM, height=1).pack(fill="x", padx=16, pady=(4, 0))

        def _confirm():
            sel = listbox.curselection()
            if not sel:
                dlg.destroy()
                return
            dev_idx = dev_indices[sel[0]]
            dev_name = devices[sel[0]]["name"]
            _stop_preview()
            self.voice.set_device(dev_idx)
            self._write("sys", f"✓ Microfone: [{dev_idx}] {dev_name}\n")
            self.tts.speak("Microfone configurado, senhor.")
            dlg.destroy()

        ok_f = tk.Frame(dlg, bg=BG)
        ok_f.pack(fill="x", padx=16, pady=8)
        tk.Button(ok_f, text="✓ Usar este microfone",
                  command=_confirm,
                  bg=CYAN, fg=BG, font=("Consolas", 9, "bold"),
                  relief="flat", padx=16, pady=6).pack(side="left")
        tk.Button(ok_f, text="Cancelar",
                  command=lambda: (_stop_preview(), dlg.destroy()),
                  bg=DIM2, fg=DIM, font=("Consolas", 8),
                  relief="flat", padx=12).pack(side="left", padx=6)

        dlg.protocol("WM_DELETE_WINDOW",
                     lambda: (_stop_preview(), dlg.destroy()))

    def _open_cyber(self):
        import subprocess, sys
        subprocess.Popen([sys.executable, "main.py"],
                         cwd=str(Path(__file__).parent.parent))