from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

KB_VERSION = "2026.12"
BASE_DIR = Path(__file__).resolve().parent
KB_PATH = Path(os.environ.get("ATLAS_KB_PATH", str(BASE_DIR / "data" / "atlas_kb.json")))
MIN_SCORE = float(os.environ.get("KB_MIN_SCORE", "10"))

TAG_PATCHES = {
    "iec-60076-1": ["sargı direnci", "winding resistance", "dc direnç", "rutin test"],
}

TR_SUFFIXES = (
    "lerindeki", "larindaki", "lerinde", "larinda", "indeki", "undaki", "ndeki",
    "sinin", "sunun", "lerin", "larin", "inin", "unun", "lerde", "larda",
    "inde", "unda", "nin", "nun", "ler", "lar", "den", "dan", "ten", "tan",
    "de", "da", "te", "ta", "si", "su", "in", "un", "ya", "ye", "yi", "yu",
    "im", "um", "iz", "uz", "i", "u", "e", "a",
)

TR_MAP = str.maketrans("ışğüöçâîû", "isguocaiu")

STOP = {
    "bir", "ve", "ile", "icin", "nasil", "nedir", "ne", "mi", "mu", "mudur", "midir",
    "hangi", "olur", "olmali", "kac", "daha", "cok", "bu", "su", "da", "de", "ki",
    "ama", "veya", "gibi", "olan", "olarak", "ise", "en", "her", "tum", "var", "yok",
    "the", "a", "an", "of", "to", "is", "are", "what", "how", "why", "and", "or",
    "in", "on", "for", "with", "please", "bana", "ben", "beni", "sen", "siz", "biz",
    "acaba", "hakkinda", "ilgili", "konusunda", "bilmek", "istiyorum", "lazim",
    "gerek", "gerekir", "olabilir", "neler", "nelerdir", "kadar", "sonra", "once",
    "gore",
}

SYNONYMS: Dict[str, List[str]] = {
    "trafo": ["transformator", "transformer"],
    "transformator": ["transformer", "trafo"],
    "dga": ["gaz", "analizi", "dissolved"],
    "pd": ["kismi", "desarj", "discharge"],
    "bil": ["yalitim", "li", "darbe"],
    "uk": ["empedans", "impedance", "kisa", "devre"],
    "oltc": ["kademe", "tap", "changer"],
    "detc": ["kademe", "tap"],
    "ct": ["akim", "trafosu", "current"],
    "vt": ["gerilim", "trafosu", "voltage"],
    "kta": ["akim", "trafosu"],
    "verim": ["efficiency", "pei", "kayip"],
    "efficiency": ["verim", "pei"],
    "kayip": ["loss", "verim"],
    "yag": ["oil"],
    "oil": ["yag"],
    "topraklama": ["earthing", "grounding", "toprak"],
    "ariza": ["fault", "failure"],
    "test": ["deney", "test"],
    "paralel": ["parallel"],
    "sogutma": ["cooling"],
    "vektor": ["vector"],
    "harmonik": ["harmonic", "kfactor"],
    "rakim": ["rakim", "altitude", "derating"],
    "rakım": ["altitude", "derating"],
    "nem": ["moisture", "su"],
    "baglanti": ["grup", "vector"],
    "standart": ["standard", "iec", "ieee", "norm"],
    "yonetmelik": ["mevzuat", "regulation"],
    "kacak": ["creepage", "sizinti"],
    "omur": ["life", "yaslanma", "aging"],
    "yaslanma": ["aging", "omur"],
    "kesici": ["breaker", "switchgear"],
    "hata": ["fault", "ariza"],
}

FIELDS = ("title", "standards", "tags", "summary", "points", "body")
FIELD_WEIGHTS = {
    "title": 6.5,
    "standards": 9.0,
    "tags": 5.0,
    "summary": 2.2,
    "points": 1.4,
    "body": 0.7,
}

CODE_RE = re.compile(r"\b(?:iec|ieee|en|ts|eu)?[- ]?(\d{3,5}(?:[.\-/]\d{1,4})*)\b")
C57_RE = re.compile(r"c\.?\s?57[.\s]?(\d{1,3})")


def norm(text: Any) -> str:
    value = str(text or "").lower().translate(TR_MAP)
    value = unicodedata.normalize("NFD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return value.replace("\u2019", "").replace("'", "")


def tokens(text: Any) -> List[str]:
    return re.findall(r"[a-z0-9]+(?:[.\-/][a-z0-9]+)*", norm(text))


def _stem_candidates(token: str) -> List[str]:
    if len(token) < 5 or not token.isalpha():
        return []
    out: List[str] = []
    for suffix in TR_SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            stem = token[: -len(suffix)]
            if stem not in out:
                out.append(stem)
    return out


def query_tokens(query: str) -> Dict[str, float]:
    raw = [t for t in tokens(query) if len(t) > 1 and t not in STOP]
    out: Dict[str, float] = {}
    for token in raw:
        if token not in out:
            out[token] = 1.0
        for stem in _stem_candidates(token):
            if stem not in out:
                out[stem] = 0.85
        for syn in SYNONYMS.get(token, []):
            if syn not in out:
                out[syn] = 0.55
    return out


def _prepare(entry: Dict[str, Any]) -> Dict[str, str]:
    tags = list(entry.get("tags") or []) + TAG_PATCHES.get(str(entry.get("id") or ""), [])
    return {
        "standards": norm(" ".join(entry.get("standards") or [])),
        "title": norm(entry.get("title", "")),
        "tags": norm(" ".join(tags)),
        "summary": norm(entry.get("summary", "")),
        "points": norm(" ".join(entry.get("points") or [])),
        "body": norm(entry.get("body", "")),
    }


def load_kb() -> List[Dict[str, Any]]:
    if not KB_PATH.exists():
        return []
    try:
        data = json.loads(KB_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [item for item in data if isinstance(item, dict) and item.get("id")] if isinstance(data, list) else []


KB: List[Dict[str, Any]] = load_kb()
INDEX = [{"entry": entry, "fields": _prepare(entry)} for entry in KB]


def query_codes(query: str) -> List[str]:
    codes = []
    for match in CODE_RE.finditer(norm(query)):
        code = match.group(1).replace("/", ".").replace("-", ".")
        if len(code) >= 3:
            codes.append(code)
    for match in C57_RE.finditer(norm(query)):
        codes.append(re.sub(r"[^a-z0-9]", "", match.group(0)))
    return codes


def _has_token(text: str, token: str) -> bool:
    if not text:
        return False
    pattern = r"(?:^|[^a-z0-9])" + re.escape(token) + r"(?:[^a-z0-9]|$)"
    if re.search(pattern, text) is not None:
        return True
    if len(token) >= 5:
        prefix = r"(?:^|[^a-z0-9])" + re.escape(token)
        return re.search(prefix, text) is not None
    return False


def score_entry(item: Dict[str, Any], qtokens: Dict[str, float], codes: List[str], phrase: str) -> float:
    fields = item["fields"]
    score = 0.0
    hits = 0.0
    for token, weight in qtokens.items():
        matched = False
        for name in FIELDS:
            if _has_token(fields[name], token):
                score += weight * FIELD_WEIGHTS[name]
                matched = True
        if matched:
            hits += weight
    total = sum(qtokens.values())
    if total:
        score += (hits / total) * 5.0

    standards_field = fields["standards"]
    title_field = fields["title"]
    for code in codes:
        digits = re.sub(r"[^0-9]", "", code)
        if not digits:
            continue
        if digits in standards_field or digits in title_field:
            score += 18.0

    if phrase and len(phrase) > 5:
        if phrase in title_field:
            score += 8.0
        elif phrase in fields["tags"] or phrase in fields["points"]:
            score += 5.0
    return score


def search(query: str, limit: int = 6) -> List[Dict[str, Any]]:
    qtokens = query_tokens(query)
    if not qtokens:
        return []
    codes = query_codes(query)
    phrase = re.sub(r"\s+", " ", norm(query).split("?")[0].split(".")[0].split(",")[0].split(";")[0].split(":")[0].split("!")[0].strip())
    phrase = phrase if len(phrase) <= 60 else ""
    ranked = []
    for item in INDEX:
        score = score_entry(item, qtokens, codes, phrase)
        if score >= MIN_SCORE:
            ranked.append({"entry": item["entry"], "score": score})
    ranked.sort(key=lambda r: r["score"], reverse=True)
    seen = set()
    out = []
    for row in ranked:
        entry_id = row["entry"].get("id")
        if entry_id in seen:
            continue
        seen.add(entry_id)
        out.append(row)
        if len(out) >= limit:
            break
    return out


def build_context(results: List[Dict[str, Any]], max_entries: int = 5, max_chars: int = 9000) -> str:
    if not results:
        return ""
    blocks = []
    used = 0
    for row in results[:max_entries]:
        entry = row["entry"]
        points = "\n".join("- " + str(p) for p in entry.get("points") or [])
        formulas = "\n".join(
            "- {}: {}".format(f.get("label", ""), f.get("expr", ""))
            for f in entry.get("formulas") or []
            if isinstance(f, dict)
        )
        block = "\n".join(
            part for part in [
                "### " + str(entry.get("title", "")),
                "Kategori: {} | Standartlar: {}".format(
                    entry.get("category", ""), ", ".join(entry.get("standards") or [])
                ),
                "Özet: " + str(entry.get("summary", "")),
                ("Önemli noktalar:\n" + points) if points else "",
                ("Formüller:\n" + formulas) if formulas else "",
                ("Doğrulanmış maddeler: " + ", ".join(str(c) for c in entry.get("clauses") or []))
                if entry.get("clauses") else "",
                "Kayıt durumu: ilk geçiş — sahibi henüz doğrulamadı; kesin sınır ve madde için standarda bakılmalı."
                if entry.get("dogrulama") else "",
                "Ayrıntı: " + str(entry.get("body", "")),
            ] if part
        )
        if used + len(block) > max_chars:
            break
        blocks.append(block)
        used += len(block)
    return "\n\n---\n\n".join(blocks)


def clauses_of(results: List[Dict[str, Any]], max_count: int = 8) -> List[str]:
    """Eşleşen kayıtlarda açıkça yazılı madde numaraları; yalnızca bunlar doğrulanmış sayılır."""
    out: List[str] = []
    for row in results:
        for clause in row["entry"].get("clauses") or []:
            text = str(clause).strip()
            if text and text not in out:
                out.append(text)
            if len(out) >= max_count:
                return out
    return out


def sources_of(results: List[Dict[str, Any]], max_count: int = 6) -> List[str]:
    out: List[str] = []
    for row in results:
        for std in row["entry"].get("standards") or []:
            std = str(std).strip()
            if std and std not in out:
                out.append(std)
            if len(out) >= max_count:
                return out
    return out
