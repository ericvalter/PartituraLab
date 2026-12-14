"""Reprodução no app: sintetiza a ``Timeline`` e toca pela saída de áudio padrão.

Usa o ``QAudioSink`` do QtMultimedia (já vem no PySide6, sem DLL extra no
Windows). ``position`` informa, em segundos de partitura, o que está soando,
para o app destacar a nota atual.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QIODevice, QObject, QTimer, Signal

from partituralab.playback import Timeline
from partituralab.synth import Mix, Mixer

TICK_MS = 30


class PlaybackError(RuntimeError):
    pass


class ScorePlayer(QObject):
    position = Signal(float)  # segundos desde o início da partitura
    finished = Signal()  # chegou ao fim (não é emitido por ``stop``)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sink = None
        self._source: _PcmSource | None = None
        self._format = None
        self._mixer: Mixer | None = None
        self._data: bytes | None = None  # a peça inteira já no formato do dispositivo
        self._offset = 0.0  # segundo da partitura onde o áudio atual começa
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)

    # ---- estado -------------------------------------------------------------

    @property
    def loaded(self) -> bool:
        return self._data is not None

    def is_playing(self) -> bool:
        return self._state() == "ActiveState"

    def is_paused(self) -> bool:
        return self._state() == "SuspendedState"

    def _state(self) -> str | None:
        # comparar pelo nome: conforme a versão do PySide6 o enum é QAudio.State ou QtAudio.State
        return self._sink.state().name if self._sink is not None else None

    # ---- comandos ------------------------------------------------------------

    def load(self, timeline: Timeline, mix: Mix) -> None:
        """Sintetiza o áudio (no formato da saída de áudio padrão)."""
        self.stop()
        self._format = _output_format()
        self._mixer = Mixer(timeline, self._format.sampleRate())
        self._data = _encode(self._mixer.samples(mix), self._format)

    def set_mix(self, mix: Mix) -> bool:
        """Troca volumes/vozes/instrumentos sem parar: o áudio segue do mesmo ponto.

        Devolve ``False`` se não há nada carregado (aí é preciso ``load``).
        """
        if self._mixer is None:
            return False
        self._data = _encode(self._mixer.samples(mix), self._format)
        if self._source is not None:
            self._source.replace(self._data)
        return True

    def unload(self) -> None:
        self.stop()
        self._mixer = None
        self._data = None

    def play(self, start: float = 0.0) -> None:
        from PySide6.QtMultimedia import QAudioSink, QMediaDevices

        if self._data is None:
            raise PlaybackError("Nada carregado para tocar.")
        self.stop()
        rate = self._format.sampleRate()
        frame = self._format.bytesPerFrame()
        first = min(int(max(start, 0.0) * rate), len(self._data) // frame)
        self._offset = first / rate
        self._source = _PcmSource(self._data, first * frame, self)
        self._sink = QAudioSink(QMediaDevices.defaultAudioOutput(), self._format, self)
        self._sink.start(self._source)
        self._timer.start()

    def pause(self) -> None:
        if self.is_playing():
            self._sink.suspend()
            self._timer.stop()

    def resume(self) -> None:
        if self.is_paused():
            self._sink.resume()
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        if self._sink is not None:
            self._sink.stop()
            self._sink.deleteLater()
            self._sink = None
        if self._source is not None:
            self._source.close()
            self._source.deleteLater()
            self._source = None

    # ---- internos ------------------------------------------------------------

    def current_time(self) -> float:
        """Segundo da partitura que está saindo no alto-falante agora."""
        if self._sink is None:
            return self._offset
        fmt = self._format
        bytes_per_second = fmt.sampleRate() * fmt.bytesPerFrame()
        # o que já foi entregue ao dispositivo menos o que ainda espera no buffer dele
        waiting = max(self._sink.bufferSize() - self._sink.bytesFree(), 0) / bytes_per_second
        return self._offset + max(self._sink.processedUSecs() / 1e6 - waiting, 0.0)

    def _tick(self) -> None:
        # o estado é conferido aqui, e não pelo sinal stateChanged: em algumas versões
        # do PySide6 o enum desse sinal não chega a slots Python (TypeError)
        if self._check_end():
            return
        self.position.emit(self.current_time())

    def _check_end(self) -> bool:
        state = self._state()
        finished = state == "IdleState" and self._source is not None and self._source.atEnd()
        failed = state == "StoppedState" and self._sink.error().name != "NoError"
        if finished or failed:
            self.stop()
            self.finished.emit()
        return finished or failed


class _PcmSource(QIODevice):
    """Entrega o áudio ao ``QAudioSink`` e deixa trocar o conteúdo sem perder a posição."""

    def __init__(self, data: bytes, position: int, parent=None):
        super().__init__(parent)
        self._data = data
        self._pos = position
        # Unbuffered: o Qt não guarda um pedaço do som antigo depois de ``replace``
        self.open(QIODevice.ReadOnly | QIODevice.Unbuffered)

    def replace(self, data: bytes) -> None:
        self._data = data  # mesmo tamanho e formato: a posição continua valendo

    def readData(self, maxlen: int) -> bytes:
        chunk = self._data[self._pos : self._pos + maxlen]
        self._pos += len(chunk)
        return chunk

    def writeData(self, _data) -> int:
        return -1

    def bytesAvailable(self) -> int:
        return len(self._data) - self._pos + super().bytesAvailable()

    def isSequential(self) -> bool:
        return True

    def atEnd(self) -> bool:
        return self._pos >= len(self._data)


def _output_format():
    """Formato da saída de áudio padrão (taxa e canais preferidos do Windows)."""
    from PySide6.QtMultimedia import QAudioFormat, QMediaDevices

    device = QMediaDevices.defaultAudioOutput()
    if device.isNull():
        raise PlaybackError("Nenhuma saída de áudio encontrada neste computador.")
    fmt = device.preferredFormat()
    if fmt.sampleRate() <= 0:
        fmt.setSampleRate(44100)
    if fmt.channelCount() <= 0:
        fmt.setChannelCount(2)
    if fmt.sampleFormat() not in (QAudioFormat.SampleFormat.Int16, QAudioFormat.SampleFormat.Float):
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    return fmt


def _encode(samples: np.ndarray, fmt) -> bytes:
    """Mono float -> bytes no formato do dispositivo (Int16 ou Float, N canais)."""
    from PySide6.QtMultimedia import QAudioFormat

    channels = max(fmt.channelCount(), 1)
    if fmt.sampleFormat() == QAudioFormat.SampleFormat.Float:
        data = np.clip(samples, -1, 1).astype("<f4")
    else:
        data = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    if channels > 1:
        data = np.repeat(data, channels)
    return data.tobytes()
