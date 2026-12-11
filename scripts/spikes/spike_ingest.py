# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx", "pypdf", "truststore"]
# ///
"""Spike de ingesta: descarga decisiones de comisarios de la FIA y extrae sus campos.

Valida tres cosas: (1) que Python puede descargar los PDFs, (2) que el texto se extrae
limpio y (3) que los campos de la plantilla se parsean bien.

Uso:  uv run spike_ingest.py           (instala las dependencias solo)
"""

import json
import re
import ssl
import sys
import time
from io import BytesIO
from pathlib import Path

import httpx
import truststore
from pypdf import PdfReader

# Usa los certificados del llavero de macOS, como el navegador.
# Si un antivirus o VPN intercepta HTTPS, así Python confía en lo mismo que Safari/Chrome.
truststore.inject_into_ssl()

BASE = "https://www.fia.com/system/files/decision-document/"
DOCS = [
    "2026_sao_paulo_grand_prix_-_infringement_-_car_12_-_unsafe_release.pdf",
    "2026_sao_paulo_grand_prix_-_infringement_-_car_16_-_causing_a_collision.pdf",
    "2026_singapore_grand_prix_-_decision_-_car_11_-_causing_a_collision_with_car_18.pdf",
]
OUT = Path(__file__).parent / "data"
RAW = OUT / "raw"
DELAY_S = 2  # pausa entre descargas, por cortesía con el servidor

FIELDS = ["No / Driver", "Competitor", "Time", "Session", "Fact", "Infringement", "Decision", "Reason"]
# Una cita = referencia completa + código al que pertenece. "Article 2" solo es ambiguo:
# puede ser del reglamento de F1 o del Appendix L del International Sporting Code.
ARTICLE_RE = re.compile(
    r"((?:Appendix [A-Z]+, )?(?:Chapter [IVX]+, )?Article [A-Z]?\d+(?:\.\d+)*[a-z]?(?: [a-z]\))?)"
    r" of the (FIA [^.,]+)"
)


def download(client: httpx.Client, name: str) -> bytes:
    path = RAW / name
    if path.exists():  # idempotente: no vuelve a bajar lo que ya está
        return path.read_bytes()
    r = client.get(BASE + name)
    r.raise_for_status()
    if "pdf" not in r.headers.get("content-type", ""):
        raise ValueError(f"no es un PDF: {r.headers.get('content-type')}")
    path.write_bytes(r.content)
    time.sleep(DELAY_S)
    return r.content


def parse(pdf_bytes: bytes) -> dict:
    text = "\n".join(p.extract_text() or "" for p in PdfReader(BytesIO(pdf_bytes)).pages)
    # Los PDFs de la FIA usan espacios no separables (\xa0); sin esto ningún patrón coincide.
    text = text.replace("\xa0", " ")

    header = {
        "event": text.splitlines()[0].strip(),
        "document": _first(r"Document\s+(\d+)", text),
        "date": _first(r"Date\s+(.+)", text),
    }

    # El cuerpo empieza después de la frase fija y termina antes del texto legal repetido.
    # Así el "Time" de la cabecera no se confunde con el del incidente, y el
    # Article 15 del texto fijo no se cuela como cita.
    body = text.split("determine the following:", 1)[-1]
    body = body.split("Competitors are reminded", 1)[0]

    labels = "|".join(re.escape(f) for f in FIELDS)
    # (?=\s) evita que "Competitors"/"Decisions" del texto se tomen como etiquetas.
    parts = re.split(rf"^({labels})(?=\s)\s*", body, flags=re.MULTILINE)
    fields = {parts[i]: " ".join(parts[i + 1].split()) for i in range(1, len(parts) - 1, 2)}

    return {
        **header,
        **{k.lower().replace(" / ", "_"): v for k, v in fields.items()},
        "articles": [
            {"ref": ref, "code": code} for ref, code in ARTICLE_RE.findall(fields.get("Infringement", ""))
        ],
        "summoned_docs": re.findall(r"\d+", _first(r"\(documents? ([^)]+)\)", text) or ""),
    }


def _first(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text)
    return m.group(1).strip() if m else None


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    records, ok = [], 0
    headers = {"User-Agent": "Mozilla/5.0 (personal research project)"}
    with httpx.Client(headers=headers, timeout=20, follow_redirects=True) as client:
        for name in DOCS:
            try:
                rec = {"file": name, **parse(download(client, name))}
                records.append(rec)
                ok += 1
                print(f"OK   {name}\n     {rec.get('no_driver')} | {rec.get('decision')} | arts={rec['articles']}")
            except (httpx.HTTPError, ssl.SSLError, ValueError) as e:
                print(f"FAIL {name}\n     {type(e).__name__}: {e}")

    out = OUT / "decisions.jsonl"
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n")
    print(f"\n{ok}/{len(DOCS)} descargados y parseados -> {out}")
    sys.exit(0 if ok == len(DOCS) else 1)


if __name__ == "__main__":
    main()
