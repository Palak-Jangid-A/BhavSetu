"""Reading photos of rate slips with Sarvam Vision (Sarvam's Document AI).

Sarvam 105B reads text only, so photos go to the Document AI "parse" job:
submit the image, poll until the job finishes, then fetch the text blocks.
It costs about ₹0.50 per page. The text then goes through the normal reply parser,
and because Document AI gives no confidence score, BhavSetu always asks the
supplier to confirm what it read from a photo.

API: POST /doc-ai/v1/job/parse (multipart), GET /doc-ai/v1/job/{id}/status,
GET /doc-ai/v1/job/{id}/results  (header: api-subscription-key)
"""

from __future__ import annotations

import time
from typing import Callable

import httpx

from .speech import LANG_CODES

TERMINAL = {"completed", "partially_completed", "failed", "rejected", "cancelled"}
PHOTO_CONFIDENCE = 0.75          # below the 0.9 bar, so the agent always confirms a photo reading


class VisionError(RuntimeError):
    pass


class SarvamVision:
    def __init__(self, api_key: str, base_url: str = "https://api.sarvam.ai", client: httpx.Client | None = None,
                 poll_every: float = 1.5, timeout: float = 90.0, sleep: Callable[[float], None] = time.sleep):
        if not api_key:
            raise VisionError("SARVAM_API_KEY is not set")
        self.base = base_url.rstrip("/") + "/doc-ai/v1/job"
        self.headers = {"api-subscription-key": api_key}
        self.client = client or httpx.Client(timeout=60)
        self.poll_every, self.timeout, self.sleep = poll_every, timeout, sleep

    def read(self, image: bytes, mime: str = "image/jpeg", lang: str | None = None) -> str:
        job_id = self._submit(image, mime, lang)
        waited = 0.0
        while True:
            status = self._status(job_id)
            if status in TERMINAL:
                break
            if waited >= self.timeout:
                raise VisionError(f"photo still processing after {self.timeout:.0f} s")
            self.sleep(self.poll_every)
            waited += self.poll_every
        if status not in ("completed", "partially_completed"):
            raise VisionError(f"Sarvam Vision job {status}")
        text = self._results(job_id)
        if not text.strip():
            raise VisionError("no text found in the photo")
        return text

    def _submit(self, image: bytes, mime: str, lang: str | None) -> str:
        ext = {"image/png": ".png"}.get(mime, ".jpg")
        data = {"output_format": "md", "content_type": "mixed"}
        if lang in LANG_CODES:
            data["language"] = LANG_CODES[lang]
        r = self.client.post(f"{self.base}/parse", headers=self.headers, data=data,
                             files={"file": (f"slip{ext}", image, mime)})
        if r.status_code == 400 and "language" in data:           # retry with Sarvam's default language
            data.pop("language")
            r = self.client.post(f"{self.base}/parse", headers=self.headers, data=data,
                                 files={"file": (f"slip{ext}", image, mime)})
        if r.status_code >= 400:
            raise VisionError(f"Sarvam Vision {r.status_code}: {r.text[:200]}")
        job_id = r.json().get("job_id")
        if not job_id:
            raise VisionError("Sarvam Vision returned no job id")
        return job_id

    def _status(self, job_id: str) -> str:
        r = self.client.get(f"{self.base}/{job_id}/status", headers=self.headers)
        if r.status_code >= 400:
            raise VisionError(f"Sarvam Vision status {r.status_code}: {r.text[:200]}")
        body = r.json()
        return str(body.get("status") or body.get("job_state") or "").lower()

    def _results(self, job_id: str) -> str:
        r = self.client.get(f"{self.base}/{job_id}/results", headers=self.headers)
        if r.status_code >= 400:
            raise VisionError(f"Sarvam Vision results {r.status_code}: {r.text[:200]}")
        return blocks_to_text(r.json())


def blocks_to_text(data) -> str:
    """Collect every text block from the results JSON, in reading order where given."""
    blocks: list[tuple[int, int, int, str]] = []

    def walk(node, page: int = 0):
        if isinstance(node, dict):
            page = int(node.get("page_number", node.get("page", page)) or page)
            text = node.get("text")
            if isinstance(text, str) and text.strip() and ("block_id" in node or "reading_order" in node):
                blocks.append((page, int(node.get("reading_order", len(blocks)) or 0), len(blocks), text.strip()))
                return
            for value in node.values():
                walk(value, page)
        elif isinstance(node, list):
            for item in node:
                walk(item, page)

    walk(data)
    if not blocks and isinstance(data, dict):           # unexpected shape: take any text fields
        def any_text(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    if k in ("text", "markdown", "content") and isinstance(v, str):
                        yield v
                    else:
                        yield from any_text(v)
            elif isinstance(node, list):
                for item in node:
                    yield from any_text(item)
        return "\n".join(t.strip() for t in any_text(data) if t.strip())
    return "\n".join(b[3] for b in sorted(blocks))
