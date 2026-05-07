"""
services/voice_engine.py
Motor de voz unificado: stream único compartilhado entre barge-in e reconhecimento.
Auto-calibra o threshold medindo silêncio E fala para achar o ponto certo.
"""
import logging
import queue
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

try:
    import sounddevice as sd
    import numpy as np
    import speech_recognition as sr
    HAS_VOICE = True
except ImportError as e:
    HAS_VOICE = False
    logger.warning(f"Voz indisponível: {e}")


def list_input_devices() -> list[dict]:
    """Retorna todos os dispositivos de entrada disponíveis."""
    if not HAS_VOICE:
        return []
    devices = []
    try:
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                devices.append({
                    "index": i,
                    "name":  d["name"],
                    "channels": d["max_input_channels"],
                    "samplerate": int(d["default_samplerate"]),
                })
    except Exception as e:
        logger.error(f"list_input_devices: {e}")
    return devices


def loopback_test(device_index: int | None = None,
                  duration: float = 3.0,
                  on_level=None) -> tuple[bool, str]:
    """
    Grava N segundos do microfone e reproduz pelos alto-falantes.
    on_level(energy: float) chamado a cada chunk durante gravação.
    Retorna (sucesso, mensagem).
    """
    if not HAS_VOICE:
        return False, "sounddevice não instalado"
    try:
        RATE = 16000
        frames = int(RATE * duration)
        buf    = np.zeros(frames, dtype=np.int16)
        pos    = [0]
        done   = threading.Event()

        def _cb(indata, f, t, s):
            end = pos[0] + f
            if end > frames:
                end = frames
            n = end - pos[0]
            buf[pos[0]:end] = indata[:n, 0]
            pos[0] = end
            if on_level:
                on_level(float(np.abs(indata[:, 0]).mean()))
            if pos[0] >= frames:
                done.set()
                raise sd.CallbackStop

        kwargs = dict(
            samplerate=RATE, channels=1, dtype="int16", callback=_cb
        )
        if device_index is not None:
            kwargs["device"] = device_index

        with sd.InputStream(**kwargs):
            done.wait(timeout=duration + 2)

        peak = float(np.abs(buf).max())
        if peak < 5:
            return False, f"Nenhum sinal detectado (pico={peak:.0f}). Verifique o microfone."

        # Reproduz
        sd.play(buf.astype(np.float32) / 32768.0, samplerate=RATE)
        sd.wait()
        return True, f"OK — pico={peak:.0f} / 32767"

    except Exception as e:
        return False, str(e)


class VoiceEngine:
    """
    Stream único de áudio que alimenta:
    - Monitor de energia (barge-in)
    - Reconhecimento de fala por VAD
    Sem conflito de dois streams simultâneos.
    """
    RATE      = 16000
    BLOCK_MS  = 30          # ms por chunk
    BLOCKSIZE = int(RATE * BLOCK_MS / 1000)   # 480 amostras

    def __init__(self):
        self._audio_q     : queue.Queue = queue.Queue()
        self._energy      : float = 0.0
        self._smooth      : float = 0.0
        self._peak        : float = 0.0
        self._alpha       : float = 0.25
        self._threshold   : int   = 50
        self._stream      = None
        self._active      : bool  = False
        self._device_index: int | None = None   # None = padrão do sistema
        self._lock        = threading.Lock()

        self._on_speech   = None
        self._on_energy   = None
        self._listen_on   : bool = False
        self._thread: threading.Thread | None = None

    def set_device(self, device_index: int | None):
        """Define o microfone a usar. Reinicia o stream se já estava ativo."""
        was_active   = self._active
        was_listening = self._listen_on
        if was_active:
            self.stop()
        self._device_index = device_index
        if was_active:
            self.start()
            if was_listening and self._on_speech:
                self.start_listening(self._on_speech)

    # ── Stream de áudio ───────────────────────────────────────────────────────

    def start(self) -> bool:
        if self._active or not HAS_VOICE:
            return self._active
        try:
            def _cb(indata, *_):
                raw = float(np.abs(indata).mean())
                self._smooth = self._alpha * raw + (1 - self._alpha) * self._smooth
                if raw > self._peak:
                    self._peak = raw
                else:
                    self._peak *= 0.97
                self._energy = raw
                if self._on_energy:
                    self._on_energy(raw, self._smooth, self._threshold)
                if self._listen_on:
                    self._audio_q.put(bytes(indata))

            kwargs = dict(
                samplerate=self.RATE, channels=1, dtype="int16",
                blocksize=self.BLOCKSIZE, callback=_cb
            )
            if self._device_index is not None:
                kwargs["device"] = self._device_index

            self._stream = sd.RawInputStream(**kwargs)
            self._stream.start()
            self._active = True
            dev_name = "padrão"
            if self._device_index is not None:
                try:
                    dev_name = sd.query_devices(self._device_index)["name"]
                except Exception:
                    pass
            logger.info(f"VoiceEngine: stream iniciado [{dev_name}]")
            return True
        except Exception as e:
            logger.error(f"VoiceEngine.start: {e}")
            return False

    def stop(self):
        self._listen_on = False
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
        self._active = False
        self._energy = self._smooth = self._peak = 0.0

    # ── Calibração automática ─────────────────────────────────────────────────

    def calibrate(self, on_status=None) -> int:
        """
        Calibração em 2 fases:
        1. Mede silêncio por 2s
        2. Pede para falar e mede fala por 2s
        Threshold = ponto médio entre silêncio e fala.
        Retorna o threshold definido.
        """
        if not self._active:
            return self._threshold

        def _measure(duration: float) -> tuple[float, float]:
            samples = []
            end = time.time() + duration
            while time.time() < end:
                samples.append(self._smooth)
                time.sleep(0.05)
            return (sum(samples)/len(samples), max(samples)) if samples else (0, 0)

        # Fase 1: silêncio
        if on_status:
            on_status("Fique em silêncio 2s...", "#ff8800")
        time.sleep(0.3)
        silence_avg, silence_max = _measure(2.0)

        # Fase 2: fala
        if on_status:
            on_status("Fale normalmente 2s...", "#00d4ff")
        time.sleep(0.2)
        speech_avg, speech_max = _measure(2.0)

        if on_status:
            on_status("Calibrado!", "#00d4ff")

        # Threshold entre silêncio e fala
        if speech_avg > silence_avg * 1.5:
            # Boa separação — usa ponto médio
            threshold = int((silence_max * 1.5 + speech_avg * 0.7) / 2)
        else:
            # Pouca diferença — usa 4× o silêncio máximo
            threshold = int(silence_max * 4)

        threshold = max(8, min(2000, threshold))
        self._threshold = threshold
        logger.info(
            f"Calibração: silêncio={silence_avg:.1f}/{silence_max:.1f} "
            f"fala={speech_avg:.1f}/{speech_max:.1f} → threshold={threshold}"
        )
        return threshold

    # ── Reconhecimento contínuo com VAD ──────────────────────────────────────

    def start_listening(self, on_speech, on_status=None):
        """Inicia reconhecimento contínuo em thread separada."""
        if not self._active:
            return
        self._on_speech = on_speech
        self._listen_on = True
        while not self._audio_q.empty():
            try:
                self._audio_q.get_nowait()
            except queue.Empty:
                break
        self._thread = threading.Thread(
            target=self._vad_loop, args=(on_status,), daemon=True
        )
        self._thread.start()

    def stop_listening(self):
        self._listen_on = False

    def _vad_loop(self, on_status):
        """
        Loop VAD: detecta fala pelo threshold, grava, manda para Google STT.
        Sem chunk fixo — processa quando o usuário para de falar.
        """
        recognizer    = sr.Recognizer()
        SILENCE_FRAMES = int(0.8 * 1000 / self.BLOCK_MS)   # 800ms silêncio → fim
        MIN_FRAMES     = int(0.3 * 1000 / self.BLOCK_MS)   # mín 300ms de fala

        speech_buf    = b""
        silence_count = 0
        speech_count  = 0
        speaking      = False

        if on_status:
            on_status("ouvindo", "#00d4ff")

        while self._listen_on:
            try:
                chunk = self._audio_q.get(timeout=0.3)
            except queue.Empty:
                continue

            data   = np.frombuffer(chunk, dtype=np.int16)
            energy = float(np.abs(data).mean())
            is_v   = energy > self._threshold

            if is_v:
                speech_buf += chunk
                speech_count += 1
                silence_count = 0
                if not speaking:
                    speaking = True
                    if on_status:
                        on_status("te ouvindo...", "#00eeff")

            elif speaking:
                speech_buf += chunk
                silence_count += 1
                if silence_count >= SILENCE_FRAMES:
                    if speech_count >= MIN_FRAMES:
                        if on_status:
                            on_status("processando...", "#ff8800")
                        self._recognize(recognizer, speech_buf, on_status)
                    speech_buf    = b""
                    speech_count  = 0
                    silence_count = 0
                    speaking      = False
                    if on_status:
                        on_status("ouvindo", "#00d4ff")

    def _recognize(self, recognizer, buf: bytes, on_status):
        try:
            audio_data = sr.AudioData(buf, self.RATE, 2)
            text = recognizer.recognize_google(audio_data, language="pt-BR").lower()
            if text and self._on_speech:
                self._on_speech(text)
        except sr.UnknownValueError:
            pass
        except sr.RequestError:
            if on_status:
                on_status("sem internet", "#ff2d6b")
        except Exception as e:
            logger.error(f"recognize: {e}")

    # ── Propriedades ──────────────────────────────────────────────────────────

    @property
    def energy(self) -> float:
        return self._energy

    @property
    def smooth(self) -> float:
        return self._smooth

    @property
    def peak(self) -> float:
        return self._peak

    @property
    def threshold(self) -> int:
        return self._threshold

    @property
    def active(self) -> bool:
        return self._active

    def is_speech(self) -> bool:
        """True se a energia suavizada está acima do threshold × 1.8 (barge-in)."""
        return self._active and self._smooth > self._threshold * 1.8