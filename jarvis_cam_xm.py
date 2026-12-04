# SENTINEL (2026-12-03): copiado de la app de escritorio de cámaras (xm_media.py, en
# ~/Documents/PROYECTOS/security-camera), que ya está probada con las GEOTEK. Si se cambia el protocolo, revisar
# también esa app y la del celular (PROTOCOLOS.md).
"""Conversión del contenedor privado XM (archivos .h264 de la SD) a MP4.

Estructura observada en las grabaciones (little-endian):
- 00 00 01 FC + 12 B (tipo, fps, ancho/8, alto/8, fecha, largo:u32) → I-frame H.264
- 00 00 01 FD + largo:u32                                            → P-frame H.264
- 00 00 01 FA + codec:u8, tasa:u8, largo:u16                          → audio (0x0E = G.711 A-law, 8 kHz)
- 00 00 01 F9 + tipo:u8, ?:u8, largo:u16                              → info (se ignora)

El video se copia sin recodificar; el audio A-law se pasa a AAC.
"""

import io
import logging
import struct
from dataclasses import dataclass, field
from fractions import Fraction

import av
import numpy as np


log = logging.getLogger(__name__)

AUDIO_ALAW = 0x0E
AUDIO_RATES = {0x01: 8000, 0x02: 8000, 0x03: 16000, 0x04: 32000}
DEFAULT_FPS = 12
AAC_FRAME = 1024


@dataclass
class XmStreams:
    video_frames: list = field(default_factory=list)  # bytes (Annex-B) por frame
    audio_alaw: bytearray = field(default_factory=bytearray)
    audio_rate: int = 8000
    fps: int = 0


def parse_xm(data):
    """Separa video y audio de un archivo XM. Tolera basura entre bloques."""
    streams = XmStreams()
    position = 0
    size = len(data)
    while position + 8 <= size:
        if data[position:position + 3] != b"\x00\x00\x01" or data[position + 3] not in (0xFC, 0xFD, 0xFA, 0xF9):
            next_marker = data.find(b"\x00\x00\x01", position + 1)
            if next_marker < 0:
                break
            position = next_marker
            continue
        kind = data[position + 3]
        if kind == 0xFC:
            if position + 16 > size:
                break
            fps = data[position + 5]
            length = struct.unpack_from("<I", data, position + 12)[0]
            start = position + 16
            if 0 < fps <= 60 and not streams.fps:
                streams.fps = fps
            streams.video_frames.append(bytes(data[start:start + length]))
        elif kind == 0xFD:
            length = struct.unpack_from("<I", data, position + 4)[0]
            start = position + 8
            streams.video_frames.append(bytes(data[start:start + length]))
        elif kind == 0xFA:
            codec, rate = data[position + 4], data[position + 5]
            length = struct.unpack_from("<H", data, position + 6)[0]
            start = position + 8
            if codec == AUDIO_ALAW:
                streams.audio_alaw += data[start:start + length]
                streams.audio_rate = AUDIO_RATES.get(rate, 8000)
        else:  # 0xF9
            length = struct.unpack_from("<H", data, position + 6)[0]
            start = position + 8
        position = start + length
    return streams


def _alaw_table():
    table = np.zeros(256, dtype=np.int16)
    for value in range(256):
        a = value ^ 0x55
        segment = (a & 0x70) >> 4
        sample = (a & 0x0F) << 4
        sample = sample + 8 if segment == 0 else (sample + 0x108) << (segment - 1)
        table[value] = sample if a & 0x80 else -sample
    return table


ALAW_TO_PCM = _alaw_table()


def decode_alaw(data):
    return ALAW_TO_PCM[np.frombuffer(bytes(data), dtype=np.uint8)]


def xm_to_mp4(data, output_path, fps_hint=None):
    """Convierte bytes XM a un MP4 (H.264 copiado + AAC). Devuelve la duración en s."""
    streams = parse_xm(data)
    if not streams.video_frames:
        raise ValueError("La grabación no contiene video.")
    fps = streams.fps or fps_hint or DEFAULT_FPS

    # El demuxer H.264 de FFmpeg arma SPS/PPS (extradata) para el MP4.
    source = av.open(io.BytesIO(b"".join(streams.video_frames)), format="h264")
    output = av.open(str(output_path), "w", format="mp4")
    try:
        video_in = source.streams.video[0]
        video_out = output.add_stream_from_template(video_in)
        audio_out = None
        if streams.audio_alaw:
            audio_out = output.add_stream("aac", rate=streams.audio_rate, layout="mono")

        frames = 0
        for packet in source.demux(video_in):
            if not packet.size:
                continue
            packet.stream = video_out
            packet.time_base = Fraction(1, fps)
            packet.pts = packet.dts = frames
            packet.duration = 1
            output.mux(packet)
            frames += 1

        if audio_out is not None:
            _encode_audio(output, audio_out, decode_alaw(streams.audio_alaw), streams.audio_rate)
    finally:
        output.close()
        source.close()
    return frames / fps


def _encode_audio(output, stream, pcm, rate):
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=rate)
    pts = 0
    for start in range(0, len(pcm), AAC_FRAME):
        chunk = pcm[start:start + AAC_FRAME]
        frame = av.AudioFrame.from_ndarray(chunk.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = rate
        frame.pts = pts
        frame.time_base = Fraction(1, rate)
        pts += len(chunk)
        for converted in resampler.resample(frame):
            for packet in stream.encode(converted):
                output.mux(packet)
    for packet in stream.encode(None):
        output.mux(packet)
