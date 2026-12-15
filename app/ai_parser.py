from __future__ import annotations

import html as html_lib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.schema_parser import fetch_html, split_ingredient

# OpenAI endpoint, model, and text size limits
API_URL = "https://api.openai.com/v1/chat/completions"
MODEL = "gpt-6-luna"
TEXT_CAP_CHARS = 45_000
TEXT_BUDGETS = (TEXT_CAP_CHARS, 12_000, 8_000)
TIMEOUT_S = 240

# YouTube Innertube player endpoint and mobile client metadata
_YT_PLAYER_URL = "https://www.youtube.com/youtubei/v1/player?prettyPrint=false"
_YT_ANDROID_UA = "com.google.android.youtube/20.10.38 (Linux; U; Android 14)"
_YT_CLIENT = {
    "clientName": "ANDROID",
    "clientVersion": "20.10.38",
    "hl": "en",
    "gl": "US",
}

# System instructions requesting strict Whiskipedia recipe JSON
_SYSTEM_PROMPT = """You extract recipes from webpage text or YouTube video descriptions and transcripts for the Whiskipedia cookbook app.
Return ONLY one JSON object with EXACTLY these keys:
{"title": str,
 "servings": int or null,
 "category": str,            // one short word: Dessert/Breakfast/Dinner/Snack...
 "tags": [str, ...],
 "prep_minutes": int or null,
 "cook_minutes": int or null,
 "ingredients": [{"qty": number or null, "unit": str, "item": str}, ...],
 "steps": [str, ...],
 "nutrition": {"calories": number or null, "protein_g": number or null,
               "carbs_g": number or null, "fat_g": number or null,
               "fiber_g": number or null, "sugar_g": number or null,
               "cholesterol_mg": number or null, "sodium_mg": number or null}
              or null}   // per serving; grams except cholesterol/sodium in mg

Rules:
- quantities are decimal numbers (0.5 = 1/2); strip the number out of item
- unit lowercase and short: cup, tbsp, tsp, g, kg, ml, l, oz, lb, clove...
- if a value is not stated on the page or video use null / [] / ""
- for video transcripts extract all spoken ingredients and cooking steps cleanly
- never invent ingredients, steps or nutrition values
- output raw JSON only, no markdown fences"""


# Raised when AI recipe extraction fails
class AIError(Exception):
    pass


# Reads the OpenAI API key from environment or local key file
def load_api_key() -> str | None:
    import os
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key
    key_file = Path(__file__).resolve().parents[1] / "openai_key.txt"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip() or None
    return None


# Extracts the 11 character YouTube video id from watch, short, embed, or youtu be URLs
def _youtube_video_id(url: str) -> str | None:
    parsed = urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host == "youtu.be":
        vid = parsed.path.strip("/").split("/")[0]
        return vid if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) else None
    if host in ("youtube.com", "m.youtube.com", "music.youtube.com"):
        if parsed.path == "/watch":
            vid = (parse_qs(parsed.query).get("v") or [""])[0]
            return vid if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) else None
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            vid = parts[1]
            return vid if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) else None
    return None


# Fetches YouTube player metadata via Innertube or falls back to page JSON
def _fetch_youtube_player(video_id: str) -> dict:
    payload = {"context": {"client": _YT_CLIENT}, "videoId": video_id}
    req = Request(
        _YT_PLAYER_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": _YT_ANDROID_UA},
    )
    try:
        with urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(data, dict) and data.get("videoDetails"):
            return data
    except Exception:
        pass

    # Fall back to parsing embedded player JSON from the standard watch HTML
    watch_html = fetch_html(f"https://www.youtube.com/watch?v={video_id}")
    match = re.search(r"var\s+ytInitialPlayerResponse\s*=\s*\{", watch_html)
    if match:
        obj, _ = json.JSONDecoder().raw_decode(watch_html, match.end() - 1)
        if isinstance(obj, dict):
            return obj
    return {}


# Picks the most readable English or fallback caption track from player metadata
def _pick_caption_track(tracks: list[dict]) -> dict | None:
    if not tracks:
        return None
    en_manual = [t for t in tracks
                 if str(t.get("languageCode", "")).lower().startswith("en")
                 and t.get("kind") != "asr"]
    if en_manual:
        return en_manual[0]
    en_any = [t for t in tracks
              if str(t.get("languageCode", "")).lower().startswith("en")]
    if en_any:
        return en_any[0]
    manual = [t for t in tracks if t.get("kind") != "asr"]
    return manual[0] if manual else tracks[0]


# Parses YouTube timedtext XML caption tracks into clean spoken transcript text
def _parse_caption_xml(xml_text: str) -> str:
    if not xml_text.strip():
        return ""
    lines: list[str] = []
    try:
        root = ET.fromstring(xml_text)
        for tag in ("p", "text"):
            nodes = root.findall(f".//{tag}")
            if not nodes:
                continue
            for node in nodes:
                chunk = "".join(node.itertext())
                chunk = html_lib.unescape(chunk)
                chunk = re.sub(r"\[(?:music|applause|laughter)\]", " ", chunk, flags=re.I)
                chunk = " ".join(chunk.split())
                if chunk:
                    lines.append(chunk)
            if lines:
                break
    except ET.ParseError:
        raw = re.sub(r"<[^>]+>", " ", html_lib.unescape(xml_text))
        return " ".join(raw.split())
    return "\n".join(lines)


# Social, affiliate, and music domains skipped when checking video description links
_SKIP_LINK_HOSTS = (
    "youtube.com", "youtu.be", "instagram.com", "facebook.com", "twitter.com",
    "x.com", "tiktok.com", "pinterest.com", "amazon.com", "amzn.to",
    "patreon.com", "linktr.ee", "spotify.com", "hooksounds.com",
    "epidemicsound.com", "musicbed.com", "artlist.io",
)


# Extracts external recipe links from a YouTube description
def _description_recipe_urls(description: str) -> list[str]:
    urls = re.findall(r"https?://[^\s<>)\"']+", description or "")
    out: list[str] = []
    for raw in urls:
        clean = raw.rstrip(".,;:!?")
        host = (urlparse(clean).hostname or "").lower().removeprefix("www.")
        if not host or any(host == bad or host.endswith("." + bad) for bad in _SKIP_LINK_HOSTS):
            continue
        if clean not in out:
            out.append(clean)
    return out


# Downloads and combines YouTube title, channel, description, and captions
def _fetch_youtube_text(video_id: str) -> str:
    player = _fetch_youtube_player(video_id)
    status = (player.get("playabilityStatus") or {}).get("status", "")
    reason = (player.get("playabilityStatus") or {}).get("reason", "")
    details = player.get("videoDetails") or {}
    if not details:
        detail = f" ({reason})" if reason else (f" ({status})" if status else "")
        raise AIError(f"Could not read YouTube video details{detail}.")

    sections: list[str] = []
    title = str(details.get("title") or "").strip()
    author = str(details.get("author") or "").strip()
    description = str(details.get("shortDescription") or "").strip()
    if title:
        sections.append(f"VIDEO TITLE: {title}")
    if author:
        sections.append(f"CHANNEL: {author}")
    if description:
        sections.append(f"VIDEO DESCRIPTION:\n{description}")

    # Download caption transcript so recipes spoken in the video are captured
    transcript = ""
    tracks = ((player.get("captions") or {})
              .get("playerCaptionsTracklistRenderer", {})
              .get("captionTracks") or [])
    track = _pick_caption_track(tracks)
    if track and track.get("baseUrl"):
        try:
            req = Request(track["baseUrl"], headers={"User-Agent": _YT_ANDROID_UA})
            with urlopen(req, timeout=20) as resp:
                cap_xml = resp.read().decode("utf-8", errors="replace")
            transcript = _parse_caption_xml(cap_xml)
            if transcript:
                sections.append(f"VIDEO TRANSCRIPT:\n{transcript}")
        except Exception:
            pass

    # For silent videos without captions, inspect a linked recipe page in the description
    if not transcript and description:
        for link in _description_recipe_urls(description)[:2]:
            try:
                linked_text = _page_text(fetch_html(link, timeout_s=10))
                if len(linked_text) > 200:
                    sections.append(f"LINKED RECIPE PAGE ({link}):\n{linked_text}")
                    break
            except Exception:
                continue

    combined = "\n\n".join(sections).strip()
    if not combined:
        raise AIError("YouTube video has no readable description or captions.")
    return combined[:TEXT_CAP_CHARS]


# Strips HTML tags and scripts down to readable page text
def _page_text(html: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t\r\f]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:TEXT_CAP_CHARS]


# Extracts a float from numeric or string values
def _num(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        m = re.search(r"\d+(?:\.\d+)?", str(value))
        return float(m.group()) if m else None


# Converts raw model JSON into Whiskipedia importer shape
def _normalize(data: dict, url: str) -> dict:
    if not isinstance(data, dict):
        raise AIError("model returned a non-object JSON payload")

    # Normalize ingredient entries from objects or raw strings
    ingredients: list[tuple[float | None, str, str]] = []
    for row in data.get("ingredients") or []:
        if isinstance(row, dict):
            qty = _num(row.get("qty"))
            unit = str(row.get("unit") or "").strip()
            item = " ".join(str(row.get("item") or "").split())
        elif isinstance(row, str):
            qty, unit, item = split_ingredient(row)
        else:
            continue
        if item:
            ingredients.append((qty, unit, item))

    # Normalize steps and optional nutrition object
    steps = [" ".join(str(s).split()) for s in data.get("steps") or [] if str(s).strip()]
    nutrition = None
    nut_raw = data.get("nutrition")
    if isinstance(nut_raw, dict):
        nutrition = {key: _num(nut_raw.get(key))
                     for key in ("calories", "protein_g", "carbs_g", "fat_g",
                                 "fiber_g", "sugar_g", "cholesterol_mg",
                                 "sodium_mg")}

    title = " ".join(str(data.get("title") or "").split()) or "Imported recipe"
    if not ingredients:
        raise AIError("model payload listed no ingredients")

    servings = _num(data.get("servings"))
    return {
        "title": title,
        "url": url,
        "source": f"AI fallback ({MODEL})",
        "servings": int(servings) if servings else None,
        "category": str(data.get("category") or "").strip() or "Imported",
        "tags": ",".join(str(t).strip() for t in data.get("tags") or [] if str(t).strip()),
        "prep_minutes": int(_num(data.get("prep_minutes")) or 0),
        "cook_minutes": int(_num(data.get("cook_minutes")) or 0),
        "ingredients": ingredients,
        "steps": steps,
        "nutrition": nutrition or {},
    }


# Strips markdown fences and isolates the JSON object
def _clean_payload(content: str) -> str:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start:end + 1]
    return text


# Sends page or video text to the OpenAI chat completions endpoint
def _request(key: str, url: str, page_text: str) -> dict:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user",
             "content": f"URL: {url}\n\nPAGE TEXT:\n{page_text}"},
        ],
        "response_format": {"type": "json_object"},
        "max_completion_tokens": 8000,
    }
    req = Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=TIMEOUT_S) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise AIError(f"OpenAI request failed: {exc}") from exc


# Fetches a webpage or YouTube video and extracts recipe fields with shrinking budgets
def ai_parse_recipe(url: str, *, api_key: str | None = None) -> dict:
    key = api_key or load_api_key()
    if not key:
        raise AIError(
            "No OpenAI API key: set OPENAI_API_KEY or create openai_key.txt "
            "beside the project root.")

    yt_id = _youtube_video_id(url)
    if yt_id:
        page_text = _fetch_youtube_text(yt_id)
    else:
        page_text = _page_text(fetch_html(url))

    last_error = "the model returned no usable recipe"
    for budget in TEXT_BUDGETS:
        text = page_text[:budget]
        if not text.strip():
            continue
        body = _request(key, url, text)
        try:
            choice = body["choices"][0]
            content = choice["message"].get("content") or ""
        except (KeyError, IndexError) as exc:
            raise AIError(f"unexpected completion shape: {body}") from exc
        finish = choice.get("finish_reason")
        try:
            data = json.loads(_clean_payload(content))
        except json.JSONDecodeError:
            last_error = (
                "the model's JSON came back incomplete "
                f"(finish_reason={finish}, {len(text)} chars of page text)")
            continue
        try:
            return _normalize(data, url)
        except AIError as exc:
            last_error = str(exc)
            continue
    raise AIError(last_error)
