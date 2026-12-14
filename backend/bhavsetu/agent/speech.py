"""Speech to text for voice notes, via Sarvam Saaras (code-mixed Indian speech).

The real-time REST endpoint accepts clips up to 30 seconds. WhatsApp voice notes
arrive as OGG/Opus; if Sarvam rejects a format and ffmpeg is installed, the clip
is converted to 16 kHz mono WAV and retried; a longer clip is split into 29-second pieces.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import httpx

LANG_CODES = {"kn": "kn-IN", "hi": "hi-IN", "ta": "ta-IN", "te": "te-IN", "en": "en-IN"}


class STTError(RuntimeError):
    pass


class SarvamSTT:
    def __init__(self, api_key: str, base_url: str = "https://api.sarvam.ai", model: str = "saaras:v4",
                 client: httpx.Client | None = None):
        if not api_key:
            raise STTError("SARVAM_API_KEY is not set")
        self.url = base_url.rstrip("/") + "/speech-to-text"
        self.model = model
        self.headers = {"api-subscription-key": api_key}
        self.client = client or httpx.Client(timeout=60)

    def transcribe(self, audio: bytes, filename: str, mime: str, lang: str | None = None) -> tuple[str, str | None]:
        try:
            return self._post(audio, filename, mime, lang)
        except STTError as first:
            chunks = _to_wav_chunks(audio, filename)
            if not chunks:
                raise STTError(f"{first} (install ffmpeg to convert or split long voice notes)") from first
            parts, detected = [], None
            for chunk in chunks:                      # clips over 30 s are split into 29 s pieces
                text, detected = self._post(chunk, "voice.wav", "audio/wav", lang)
                parts.append(text)
            return " ".join(p for p in parts if p), detected

    def _post(self, audio: bytes, filename: str, mime: str, lang: str | None) -> tuple[str, str | None]:
        data = {"model": self.model, "mode": "codemix"}
        if lang in LANG_CODES:
            data["language_code"] = LANG_CODES[lang]
        r = self.client.post(self.url, headers=self.headers, data=data, files={"file": (filename, audio, mime)})
        if r.status_code >= 400:
            raise STTError(f"Sarvam STT {r.status_code}: {r.text[:200]}")
        body = r.json()
        return body.get("transcript", ""), body.get("language_code")


def _to_wav_chunks(audio: bytes, filename: str, seconds: int = 29) -> list[bytes]:
    """Convert to 16 kHz mono WAV, split into pieces Sarvam's real-time API accepts. Needs ffmpeg."""
    if not shutil.which("ffmpeg"):
        return []
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / (Path(filename).name or "in.bin")
        src.write_bytes(audio)
        result = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", "16000",
                                 "-f", "segment", "-segment_time", str(seconds), str(Path(tmp) / "part%03d.wav")],
                                capture_output=True)
        if result.returncode != 0:
            return []
        return [p.read_bytes() for p in sorted(Path(tmp).glob("part*.wav"))]
