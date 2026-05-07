import asyncio
import ctypes
import logging
import os
import queue
import tempfile
import time
import wave
from pathlib import Path
from threading import Thread, Event

logger = logging.getLogger(__name__)

VOICES = {
    "JARVIS (Britânico)": "en-GB-RyanNeural",
    "Antonio (BR)":        "pt-BR-AntonioNeural",
    "Francisca (BR)":      "pt-BR-FranciscaNeural",
}
VOICE_KEYS    = list(VOICES.keys())
DEFAULT_VOICE = "JARVIS (Britânico)"

VOICE_SAMPLE_PATH = Path(__file__).parent.parent / "my_voice.wav"

# Limiar de energia do microfone para barge-in (ajuste se necessário)
BARGEIN_THRESHOLD = 800


# ── Monitoramento de microfone ────────────────────────────────────────────────

class MicMonitor:
    """
    Monitora energia do microfone em tempo real.
    Suporta calibração automática de threshold pelo ruído ambiente.
    """

    def __init__(self):
        self._energy: float   = 0.0
        self._smooth: float   = 0.0   # média suavizada (EMA)
        self._peak:   float   = 0.0   # pico recente para visualização
        self._stream  = None
        self._active  = False
        self._threshold: int  = BARGEIN_THRESHOLD
        self._alpha: float    = 0.3   # fator de suavização EMA

    def start(self):
        if self._active:
            return
        try:
            import sounddevice as sd
            import numpy as np

            def _cb(indata, *_):
                raw = float(np.abs(indata).mean())
                self._energy = raw
                # EMA para suavizar picos de ruído curtos
                self._smooth = self._alpha * raw + (1 - self._alpha) * self._smooth
                if raw > self._peak:
                    self._peak = raw
                else:
                    self._peak *= 0.98   # decai lentamente

            self._stream = sd.InputStream(
                channels=1, dtype="int16", blocksize=256, callback=_cb
            )
            self._stream.start()
            self._active = True
            logger.info("MicMonitor iniciado")
        except Exception as e:
            logger.warning(f"MicMonitor não iniciou: {e}")

    def stop(self):
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
        self._active = False
        self._energy = self._smooth = self._peak = 0.0

    def calibrate(self, duration: float = 2.5) -> int:
        """
        Mede ruído ambiente durante `duration` segundos e define o threshold
        de barge-in automaticamente. Chame com o microfone já ligado e
        o usuário em silêncio.
        Retorna o threshold definido.
        """
        if not self._active:
            return self._threshold
        import time
        samples = []
        t_end = time.time() + duration
        while time.time() < t_end:
            samples.append(self._smooth)
            time.sleep(0.05)
        if not samples:
            return self._threshold
        ambient_mean = sum(samples) / len(samples)
        ambient_max  = max(samples)
        # Threshold = máx do ambiente × 2.5  (mínimo 300, máximo 5000)
        new_threshold = int(max(300, min(5000, max(ambient_mean * 3.5, ambient_max * 2.0))))
        self._threshold = new_threshold
        logger.info(f"Calibração: ambiente={ambient_mean:.1f} máx={ambient_max:.1f} "
                    f"→ threshold={new_threshold}")
        return new_threshold

    def is_speech(self) -> bool:
        """True quando a energia suavizada ultrapassa o threshold calibrado."""
        return self._active and self._smooth > self._threshold

    @property
    def energy(self) -> float:
        return self._energy

    @property
    def smooth_energy(self) -> float:
        return self._smooth

    @property
    def peak_energy(self) -> float:
        return self._peak

    @property
    def threshold(self) -> int:
        return self._threshold

    @threshold.setter
    def threshold(self, value: int):
        self._threshold = max(100, int(value))

    @property
    def active(self) -> bool:
        return self._active


# ── Playback MCI ──────────────────────────────────────────────────────────────

def _mci_play_interruptible(path: str, mic: MicMonitor, stop_event: Event) -> bool:
    """
    Toca MP3 via MCI. Interrompe apenas se o usuário falar de forma
    sustentada (evita falso positivo por som dos próprios alto-falantes).
    Retorna True se foi interrompido.
    """
    winmm      = ctypes.windll.winmm
    alias      = "jarvis_barge"
    interrupted = False
    buf        = ctypes.create_unicode_buffer(256)

    # Quantos frames consecutivos de voz exigimos antes de interromper.
    # 80ms por frame × 6 = ~480ms de fala sustentada.
    BARGE_FRAMES_NEEDED = 6
    speech_frames = 0

    try:
        winmm.mciSendStringW(f'open "{path}" type mpegvideo alias {alias}', None, 0, None)
        winmm.mciSendStringW(f'play {alias}', None, 0, None)

        # Janela cega: ignora os primeiros 700ms (bleed dos speakers)
        time.sleep(0.7)

        while True:
            winmm.mciSendStringW(f'status {alias} mode', buf, 256, None)
            if buf.value != "playing":
                break
            if stop_event.is_set():
                interrupted = True
                break

            if mic.active:
                # Usa threshold 1.8× maior durante playback para ignorar bleed
                if mic.smooth_energy > mic.threshold * 1.8:
                    speech_frames += 1
                    if speech_frames >= BARGE_FRAMES_NEEDED:
                        interrupted = True
                        logger.info(
                            f"Barge-in: {speech_frames} frames "
                            f"(energia={mic.smooth_energy:.0f} thr={mic.threshold})"
                        )
                        break
                else:
                    speech_frames = max(0, speech_frames - 1)

            time.sleep(0.08)

    finally:
        winmm.mciSendStringW(f'stop {alias}', None, 0, None)
        winmm.mciSendStringW(f'close {alias}', None, 0, None)

    return interrupted


# ── Motor de fala ─────────────────────────────────────────────────────────────

class TTSEngine:
    """Síntese de voz via Microsoft Edge Neural TTS com suporte a barge-in."""

    def __init__(self):
        self._queue: queue.Queue = queue.Queue()
        self._voice_key = DEFAULT_VOICE
        self._loop = asyncio.new_event_loop()
        self._mic = MicMonitor()
        self._stop_current    = Event()
        self._bargein_enabled = False   # desativado por padrão — ativa após calibrar
        self._on_interrupted: callable = None
        self._speaking        = False   # True enquanto fala
        Thread(target=self._run, daemon=True).start()

    @property
    def voice_key(self) -> str:
        return self._voice_key

    def set_voice(self, key: str):
        if key in VOICES:
            self._voice_key = key

    def set_bargein(self, enabled: bool):
        self._bargein_enabled = enabled
        if enabled:
            self._mic.start()
        else:
            self._mic.stop()

    def set_on_interrupted(self, callback: callable):
        """Callback chamado quando o usuário interrompe a fala."""
        self._on_interrupted = callback

    def speak(self, text: str):
        if text:
            # Cancela fala atual se houver
            self._stop_current.set()
            self._queue.put(text)

    def stop(self):
        self._stop_current.set()

    def _run(self):
        asyncio.set_event_loop(self._loop)
        while True:
            text = self._queue.get()
            self._stop_current.clear()
            try:
                self._loop.run_until_complete(self._speak_async(text))
            except Exception as e:
                logger.error(f"TTS error: {e}")

    async def _speak_async(self, text: str):
        tmp_name = None
        try:
            import edge_tts
            voice = VOICES[self._voice_key]
            tmp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
            tmp_name = tmp.name
            tmp.close()
            await edge_tts.Communicate(text, voice).save(tmp_name)

            if self._bargein_enabled:
                interrupted = _mci_play_interruptible(tmp_name, self._mic, self._stop_current)
                if interrupted and self._on_interrupted:
                    self._on_interrupted()
            else:
                winmm = ctypes.windll.winmm
                alias = "jarvis_plain"
                winmm.mciSendStringW(f'open "{tmp_name}" type mpegvideo alias {alias}', None, 0, None)
                winmm.mciSendStringW(f'play {alias} wait', None, 0, None)
                winmm.mciSendStringW(f'close {alias}', None, 0, None)

        except Exception as e:
            logger.error(f"edge-tts falhou: {e}")
            self._fallback_speak(text)
        finally:
            if tmp_name:
                try:
                    os.unlink(tmp_name)
                except Exception:
                    pass

    def _fallback_speak(self, text: str):
        try:
            import pyttsx3
            engine = pyttsx3.init()
            engine.say(text)
            engine.runAndWait()
        except Exception as e:
            logger.error(f"Fallback TTS falhou: {e}")


# ── Gravador de voz ───────────────────────────────────────────────────────────

class VoiceRecorder:
    def __init__(self):
        try:
            import sounddevice as sd  # noqa: F401
            self._ready = True
        except ImportError:
            self._ready = False

    @property
    def ready(self) -> bool:
        return self._ready

    def record(self, duration: int = 5, samplerate: int = 16000,
               on_done=None, on_error=None):
        if not self._ready:
            if on_error:
                on_error("sounddevice não disponível.")
            return
        Thread(target=self._record_thread,
               args=(duration, samplerate, on_done, on_error), daemon=True).start()

    def _record_thread(self, duration, samplerate, on_done, on_error):
        try:
            import sounddevice as sd
            import numpy as np
            data = sd.rec(int(duration * samplerate), samplerate=samplerate,
                          channels=1, dtype="int16")
            sd.wait()
            with wave.open(str(VOICE_SAMPLE_PATH), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(samplerate)
                wf.writeframes(data.tobytes())
            if on_done:
                on_done(str(VOICE_SAMPLE_PATH))
        except Exception as e:
            logger.error(f"Gravação falhou: {e}")
            if on_error:
                on_error(str(e))
