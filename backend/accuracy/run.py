"""Measure how accurately BhavSetu reads owner and supplier messages.

    python -m accuracy.run                      # typed sets, offline parser
    python -m accuracy.run --llm sarvam         # typed sets, as the app reads them: Sarvam 105B + rules backstop
    python -m accuracy.run --llm sarvam-raw     # Sarvam 105B on its own, no rules
    python -m accuracy.run --set real --llm sarvam   # your own voice notes and photos (see accuracy/real)

Writes accuracy/report.md with per-field accuracy and every miss, so the numbers can be checked.
The typed sets were written by the team to cover common styles; they are a regression check,
not a measure of real-world accuracy. Real recordings are.
"""

from __future__ import annotations

import argparse
import csv
import json
import time
import unicodedata
from datetime import date
from pathlib import Path

from bhavsetu.agent.config import load_settings
from bhavsetu.agent.llm import MockLLM, ResilientLLM, SarvamLLM
from bhavsetu.agent.speech import SarvamSTT
from bhavsetu.agent.vision import SarvamVision

HERE = Path(__file__).parent
TODAY = date(2026, 12, 1)            # the typed sets use dates relative to this day
ORDERS = [{"ref": "RAVI-0412", "customer": "Ravi Engineering", "due": "2026-12-20"}]
BUYERS = ["Ravi Engineering"]
REAL_FIELDS = {"expect_kind": "kind", "expect_rate": "rate", "expect_freight": "freight",
               "expect_delivery": "delivery_date", "expect_intent": "intent", "expect_material": "material",
               "expect_quantity": "quantity"}


def make_llm(mode: str):
    if mode == "mock":
        return MockLLM()
    s = load_settings()
    if not s.sarvam_api_key:
        raise SystemExit("SARVAM_API_KEY is not set (put it in .env).")
    vision = SarvamVision(s.sarvam_api_key, s.sarvam_base_url)
    sarvam = SarvamLLM(s.sarvam_api_key, s.sarvam_base_url, s.sarvam_model, s.sarvam_reasoning_effort, vision=vision)
    if mode == "sarvam-raw":
        return sarvam
    return ResilientLLM(sarvam, MockLLM(), lambda *a, **k: None)        # exactly what the app runs


def matches(expected, actual) -> bool:
    options = expected if isinstance(expected, list) else [expected]
    for want in options:
        if isinstance(want, bool) or isinstance(actual, bool):
            if actual is want or (actual is None and want is False):
                return True
        elif isinstance(want, (int, float)):
            if isinstance(actual, (int, float)) and abs(float(actual) - float(want)) < 0.5:
                return True
        elif str(actual if actual is not None else "").strip().lower() == str(want).strip().lower():
            return True
    return False


def score(cases: list[dict], read) -> dict:
    fields: dict[str, list[int]] = {}
    misses, full, times = [], 0, []
    for case in cases:
        started = time.monotonic()
        try:
            got = read(case)
            error = None
        except Exception as exc:  # noqa: BLE001
            got, error = {}, str(exc)[:160]
        times.append(time.monotonic() - started)
        all_ok = error is None
        for field, want in case["expect"].items():
            ok = error is None and matches(want, got.get(field))
            fields.setdefault(field, [0, 0])
            fields[field][0] += ok
            fields[field][1] += 1
            if not ok:
                all_ok = False
                misses.append((case["id"], case.get("text", case.get("file", "")), field, want,
                               error or got.get(field)))
        full += all_ok
    return {"n": len(cases), "full": full, "fields": fields, "misses": misses,
            "avg_s": sum(times) / max(1, len(times))}


def load_jsonl(name: str) -> list[dict]:
    return [json.loads(line) for line in (HERE / "cases" / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def run_typed(llm) -> list[tuple[str, dict]]:
    def supplier(case):
        r = llm.parse_supplier(case["text"], TODAY, case.get("context"))
        return r.model_dump(mode="json")

    def owner(case):
        r = llm.parse_owner(case["text"], TODAY, ORDERS, BUYERS)
        return r.model_dump(mode="json")

    return [("Supplier replies (typed)", score(load_jsonl("supplier_text.jsonl"), supplier)),
            ("Owner requests (typed)", score(load_jsonl("owner_text.jsonl"), owner)),
            ("Supplier replies (typed, held out)", score(load_jsonl("holdout_supplier.jsonl"), supplier)),
            ("Owner requests (typed, held out)", score(load_jsonl("holdout_owner.jsonl"), owner))]


def char_error_rate(reference: str, hypothesis: str) -> float:
    def norm(s):
        s = unicodedata.normalize("NFC", s.lower())
        return "".join(ch for ch in s if ch.isalnum())
    ref, hyp = norm(reference), norm(hypothesis)
    if not ref:
        return 0.0
    prev = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        cur = [i]
        for j, hc in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return prev[-1] / len(ref)


def run_real(llm, mode: str) -> list[tuple[str, dict]]:
    manifest = HERE / "real" / "manifest.csv"
    rows = list(csv.DictReader(manifest.open(encoding="utf-8")))
    s = load_settings()
    stt = SarvamSTT(s.sarvam_api_key, s.sarvam_base_url, s.sarvam_stt_model) if mode != "mock" else None
    cers: list[float] = []
    cases = []
    for i, row in enumerate(rows):
        expect = {}
        for col, field in REAL_FIELDS.items():
            value = (row.get(col) or "").strip()
            if value:
                expect[field] = float(value) if field in ("rate", "freight", "quantity") else value
        cases.append({"id": f"r{i + 1:02d} {row['file']}", "file": row["file"], "row": row, "expect": expect})

    def read(case):
        row = case["row"]
        kind, lang = row["kind"].strip(), row["lang"].strip() or None
        if kind == "text":
            text = row["transcript"]
        else:
            path = HERE / "real" / row["file"]
            if not path.exists():
                raise FileNotFoundError(f"{row['file']} is not in accuracy/real")
            data = path.read_bytes()
            if kind == "voice":
                if not stt:
                    raise RuntimeError("voice notes need --llm sarvam")
                text, _ = stt.transcribe(data, path.name, "audio/" + path.suffix.lstrip("."), lang)
                if row.get("transcript"):
                    cers.append(char_error_rate(row["transcript"], text))
            else:
                mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
                text, _ = llm.read_image({"bytes": data, "mime": mime, "lang": lang})
        case["heard"] = text
        if row["from"].strip() == "owner":
            return llm.parse_owner(text, TODAY, ORDERS, BUYERS).model_dump(mode="json")
        return llm.parse_supplier(text, TODAY, None).model_dump(mode="json")

    result = score(cases, read)
    result["cer"] = sum(cers) / len(cers) if cers else None
    result["heard"] = [(c["id"], c.get("heard", "")) for c in cases]
    return [("Real voice notes, photos and messages", result)]


def report(sections: list[tuple[str, dict]], mode: str) -> str:
    name = {"mock": "offline parser", "sarvam": "Sarvam 105B with the rules as backstop, as the app runs",
            "sarvam-raw": "Sarvam 105B on its own"}[mode]
    out = [f"# BhavSetu reading accuracy ({name})", "",
           f"Run on {date.today():%d %b %Y}. Each field counts as right only if it matches exactly "
           "(numbers within ₹0.50, dates to the day).", ""]
    for title, r in sections:
        out += [f"## {title}", "",
                f"**{r['full']} of {r['n']} messages read completely right** "
                f"({100 * r['full'] / max(1, r['n']):.0f}%), {r['avg_s']:.2f} s per message on average.", ""]
        if r.get("cer") is not None:
            out += [f"Transcription character error rate against your reference transcripts: {100 * r['cer']:.1f}%.", ""]
        out += ["| Field | Right | Accuracy |", "|---|---|---|"]
        for field, (ok, n) in sorted(r["fields"].items(), key=lambda kv: -kv[1][1]):
            out.append(f"| {field} | {ok} of {n} | {100 * ok / n:.0f}% |")
        out.append("")
        if r["misses"]:
            out += ["Misses:", "", "| Case | Message | Field | Expected | Got |", "|---|---|---|---|---|"]
            for cid, text, field, want, got in r["misses"]:
                text = str(text).replace("|", "/")[:70]
                out.append(f"| {cid} | {text} | {field} | {want} | {got} |")
            out.append("")
        if r.get("heard"):
            out += ["What was heard or read:", ""] + [f"- {cid}: “{h}”" for cid, h in r["heard"] if h] + [""]
    if any("(typed" in t for t, _ in sections):
        out += ["The typed sets were written by the team to cover common styles. The offline parser was improved "
                "using the first two sets only; the held-out sets were written beforehand and never used for tuning, "
                "so they show how it copes with phrasing it hasn't seen. Real recordings from suppliers are the "
                "real measure (`--set real`).", ""]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm", choices=["mock", "sarvam", "sarvam-raw"], default="mock")
    ap.add_argument("--set", choices=["typed", "real", "all"], default="typed")
    ap.add_argument("--out", default=str(HERE / "report.md"))
    args = ap.parse_args()
    llm = make_llm(args.llm)
    sections = []
    if args.set in ("typed", "all"):
        sections += run_typed(llm)
    if args.set in ("real", "all"):
        sections += run_real(llm, args.llm)
    text = report(sections, args.llm)
    Path(args.out).write_text(text, encoding="utf-8")
    for title, r in sections:
        print(f"{title}: {r['full']}/{r['n']} fully right; " +
              ", ".join(f"{f} {ok}/{n}" for f, (ok, n) in r["fields"].items()))
    print(f"Report written to {args.out}")


if __name__ == "__main__":
    main()
