"""
Unacademy Pixel-Perfect Modern Video Player (Mobile & Desktop Responsive)
Runs on http://localhost:8080/
"""

import asyncio
import gzip
import json
import logging
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("uadl_player")

BASE_DIR = Path(__file__).resolve().parent
TOKEN_FILE = BASE_DIR / "token.txt"
PUBLIC_INDEX = BASE_DIR / "public" / "index.html"

PLAYER_ORIGIN = "https://player.uacdn.net"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

app = FastAPI(title="Unacademy Video Player")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def parse_target(input_str: str) -> dict:
    s = input_str.strip()

    if "/lesson-raw/" in s:
        match = re.search(r'/lesson-raw/([A-Za-z0-9]+)', s)
        if match:
            media_uid = match.group(1).upper()
            return {
                "type": "direct_media",
                "media_uid": media_uid,
                "class_uid": media_uid,
                "media_url": f"https://uamedia.uacdn.net/lesson-raw/{media_uid}/output.webm",
                "data_url": f"https://player.uacdn.net/lesson-raw/{media_uid}/data.json",
                "title": f"Lesson {media_uid}",
                "educator": "Educator"
            }

    for marker in ["/class/", "/lesson/"]:
        if marker in s:
            rest = s.split(marker)[1]
            parts = re.split(r'[/&?#]', rest)
            if len(parts) >= 2 and is_valid_uid(parts[1]):
                return {"type": "class_uid", "class_uid": parts[1].upper()}
            if len(parts) >= 1 and is_valid_uid(parts[0]):
                return {"type": "class_uid", "class_uid": parts[0].upper()}

    if "liveclass=" in s:
        part = s.split("liveclass=")[1].split("&")[0].split("#")[0]
        if is_valid_uid(part):
            return {"type": "class_uid", "class_uid": part.upper()}

    if is_valid_uid(s):
        if len(s) >= 16:
            return {
                "type": "direct_media",
                "media_uid": s.upper(),
                "class_uid": s.upper(),
                "media_url": f"https://uamedia.uacdn.net/lesson-raw/{s.upper()}/output.webm",
                "data_url": f"https://player.uacdn.net/lesson-raw/{s.upper()}/data.json",
                "title": f"Lesson {s.upper()}",
                "educator": "Educator"
            }
        return {"type": "class_uid", "class_uid": s.upper()}

    raise ValueError(f"Could not parse URL or UID: {input_str}")


def is_valid_uid(s: str) -> bool:
    return len(s) >= 6 and s.isalnum()


async def fetch_class_meta(input_str: str, token: Optional[str] = None) -> dict:
    parsed = parse_target(input_str)

    if parsed["type"] == "direct_media":
        media_uid = parsed["media_uid"]
        return {
            "class_uid": media_uid,
            "media_uid": media_uid,
            "title": f"Lesson {media_uid}",
            "educator": "Educator",
            "media_host": "uamedia.uacdn.net",
            "data_host": "player.uacdn.net",
            "webm_file": "output.webm",
            "media_url": f"https://uamedia.uacdn.net/lesson-raw/{media_uid}/output.webm",
            "data_url": f"https://player.uacdn.net/lesson-raw/{media_uid}/data.json",
            "slides_pdf": None,
            "duration_sec": 0.0,
            "duration_min": 0.0
        }

    uid = parsed["class_uid"]
    if not token and TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()

    headers = {
        "Authorization": f"Bearer {token.strip()}" if token else "",
        "Accept": "application/json, text/plain, */*",
        "Origin": PLAYER_ORIGIN,
        "Referer": f"{PLAYER_ORIGIN}/",
        "User-Agent": UA,
    }

    async with httpx.AsyncClient(timeout=25.0) as client:
        details_url = f"https://api.unacademy.com/v1/uplus/classes/{uid}/details/"
        replay_url = f"https://unacademy.com/api/v1/uplus/classes/{uid}/replay_token/?include_meta_json=1"

        det_resp = await client.get(details_url, headers=headers)
        if det_resp.status_code in (401, 403):
            raise HTTPException(status_code=401, detail="Token expired or unauthorized.")
        if det_resp.status_code != 200:
            raise HTTPException(status_code=det_resp.status_code, detail="API Error")

        rep_resp = await client.get(replay_url, headers=headers)
        if rep_resp.status_code != 200:
            raise HTTPException(status_code=rep_resp.status_code, detail="API Replay Error")

        details = det_resp.json()
        replay = rep_resp.json()

        video_url = details.get("video_url") or details.get("videoUrl") or ""
        media_uid = ""
        if "uid=" in video_url:
            media_uid = video_url.split("uid=")[1].split("&")[0].split("#")[0]

        cfg = replay.get("domain_config") or {}
        media_host = cfg.get("media_domain") or "uamedia.uacdn.net"
        data_host = cfg.get("data_domain") or "player.uacdn.net"

        meta = replay.get("meta_json") or {}
        webm_file = (meta.get("webm_video_file") or {}).get("file") or "output.webm"

        duration = 0.0
        if "range" in meta and isinstance(meta["range"], dict):
            try:
                keys = [float(k) for k in meta["range"].keys()]
                if keys:
                    duration = max(keys) / 1e6
            except Exception:
                pass
        if duration == 0.0:
            duration = float(details.get("video_duration") or 0.0)

        author = details.get("author") or {}
        educator = author.get("name") or f"{author.get('first_name', '')} {author.get('last_name', '')}".strip() or "Educator"
        title = details.get("name") or uid
        slides_pdf = (details.get("slides_pdf") or {}).get("with_annotation")

        return {
            "class_uid": uid,
            "media_uid": media_uid,
            "title": title,
            "educator": educator,
            "duration_sec": duration,
            "duration_min": round(duration / 60.0, 1),
            "webm_file": webm_file,
            "media_host": media_host,
            "data_host": data_host,
            "media_url": f"https://{media_host}/lesson-raw/{media_uid}/{webm_file}" if media_uid else "",
            "data_url": f"https://{data_host}/lesson-raw/{media_uid}/data.json" if media_uid else "",
            "slides_pdf": slides_pdf,
        }


@app.get("/", response_class=HTMLResponse)
async def index():
    if PUBLIC_INDEX.exists():
        return PUBLIC_INDEX.read_text(encoding="utf-8")
    return "<h1>Player HTML not found</h1>"


@app.post("/api/player/load")
async def player_load(req: Request):
    body = await req.json()
    url = body.get("url", "").strip()
    token = body.get("token", "").strip() or (TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else None)

    if not url:
        raise HTTPException(status_code=400, detail="URL or UID required")

    meta = await fetch_class_meta(url, token)
    data_url = meta.get("data_url")

    headers = {
        "User-Agent": UA,
        "Origin": PLAYER_ORIGIN,
        "Referer": f"{PLAYER_ORIGIN}/",
    }

    events_list = []
    duration = meta.get("duration_sec", 0.0)

    if data_url:
        async with httpx.AsyncClient(timeout=25.0) as client:
            try:
                resp = await client.get(data_url, headers=headers)
                if resp.status_code == 200:
                    raw_bytes = resp.content
                    try:
                        text = gzip.decompress(raw_bytes).decode("utf-8")
                    except Exception:
                        text = raw_bytes.decode("utf-8")
                    raw_data = json.loads(text)

                    if isinstance(raw_data, list):
                        for chunk in raw_data:
                            if isinstance(chunk, list):
                                events_list.extend(chunk)
                            elif isinstance(chunk, dict):
                                events_list.append(chunk)

                    if events_list:
                        last_ev = events_list[-1]
                        last_p = last_ev.get("p_time", 0)
                        if last_p and duration == 0.0:
                            duration = float(last_p) / 1e6
            except Exception as e:
                logger.warning(f"Could not load data.json: {e}")

    meta["duration_sec"] = duration
    meta["duration_min"] = round(duration / 60.0, 1)

    slides = {}
    slide_changes = []
    strokes_by_slide = {}
    laser_pointers = []

    current_slide_id = 1
    pen_color = "#2C3844"
    pen_mode = "marker"
    pen_scale = 1.0
    eraser_scale = 1.0
    open_stroke = None

    for ev in events_list:
        plugin = ev.get("plugin", "")
        raw_b = ev.get("data", {})
        inner = (raw_b.get("data") if isinstance(raw_b.get("data"), dict) else raw_b) if isinstance(raw_b, dict) else {}
        if not isinstance(inner, dict):
            continue
        kind = inner.get("e", "")
        p_time = ev.get("p_time", 0)
        t_sec = float(p_time) / 1e6

        if plugin == "dcn":
            if kind == "as":
                s_id = inner.get("i")
                s_url = inner.get("u")
                if s_id is not None and s_url:
                    if s_id not in slides:
                        slides[s_id] = {
                            "id": s_id,
                            "url": s_url,
                            "first_seen_sec": t_sec,
                            "background": inner.get("bc", "#000000")
                        }
            elif kind == "sc":
                s_id = inner.get("s")
                if s_id is not None:
                    current_slide_id = s_id
                    slide_changes.append({"t_us": p_time, "slide_id": s_id})
            elif kind == "cc":
                if inner.get("c"):
                    pen_color = inner["c"]
            elif kind == "mc":
                if inner.get("m"):
                    pen_mode = inner["m"]
            elif kind == "pstc":
                if inner.get("s"):
                    pen_scale = float(inner["s"])
            elif kind == "estc":
                if inner.get("s"):
                    eraser_scale = float(inner["s"])

        elif plugin == "cw":
            target_slide = raw_b.get("id", current_slide_id)
            if target_slide not in strokes_by_slide:
                strokes_by_slide[target_slide] = []

            if kind == "d":
                pt = inner.get("p")
                if pt and isinstance(pt, dict) and "x" in pt and "y" in pt:
                    mode = inner.get("mode") or pen_mode
                    w = (eraser_scale * 44 if mode == "eraser" else (24 if mode == "highlighter" else 3.8)) * pen_scale
                    open_stroke = {
                        "start_us": p_time,
                        "end_us": p_time,
                        "mode": mode,
                        "color": pen_color,
                        "width": round(w, 1),
                        "pts": [[round(pt["x"], 4), round(pt["y"], 4)]]
                    }
                    laser_pointers.append({"t_us": p_time, "x": round(pt["x"], 4), "y": round(pt["y"], 4)})
            elif kind == "m":
                pt = inner.get("p")
                if pt and isinstance(pt, dict) and "x" in pt and "y" in pt:
                    if open_stroke:
                        open_stroke["pts"].append([round(pt["x"], 4), round(pt["y"], 4)])
                        open_stroke["end_us"] = p_time
                    laser_pointers.append({"t_us": p_time, "x": round(pt["x"], 4), "y": round(pt["y"], 4)})
            elif kind == "u":
                pt = inner.get("p")
                if open_stroke:
                    if pt and isinstance(pt, dict) and "x" in pt and "y" in pt:
                        open_stroke["pts"].append([round(pt["x"], 4), round(pt["y"], 4)])
                    open_stroke["end_us"] = p_time
                    strokes_by_slide[target_slide].append(open_stroke)
                    open_stroke = None
                if pt and isinstance(pt, dict) and "x" in pt and "y" in pt:
                    laser_pointers.append({"t_us": p_time, "x": round(pt["x"], 4), "y": round(pt["y"], 4)})
            elif kind == "p":
                pt = inner.get("p")
                if pt and isinstance(pt, dict) and "x" in pt and "y" in pt:
                    laser_pointers.append({"t_us": p_time, "x": round(pt["x"], 4), "y": round(pt["y"], 4)})
            elif kind == "ea":
                strokes_by_slide[target_slide] = []
                open_stroke = None

    return {
        "status": "ok",
        "meta": meta,
        "slides": slides,
        "slide_changes": slide_changes,
        "strokes_by_slide": strokes_by_slide,
        "laser_pointers": laser_pointers,
        "stream_url": f"/api/proxy/media?url={urllib.parse.quote(meta['media_url'])}" if meta.get("media_url") else ""
    }


@app.api_route("/api/proxy/media", methods=["GET", "HEAD"])
async def proxy_media(url: str, request: Request):
    if not url:
        raise HTTPException(status_code=400, detail="Missing URL")

    headers = {
        "User-Agent": UA,
        "Origin": PLAYER_ORIGIN,
        "Referer": f"{PLAYER_ORIGIN}/",
    }
    range_header = request.headers.get("Range")
    if range_header:
        headers["Range"] = range_header

    client = httpx.AsyncClient(timeout=60.0)
    req = client.build_request("GET", url, headers=headers)
    resp = await client.send(req, stream=True)

    async def stream_content():
        async for chunk in resp.aiter_bytes(chunk_size=131072):
            yield chunk
        await resp.aclose()
        await client.aclose()

    response_headers = {
        "Accept-Ranges": "bytes",
        "Content-Type": resp.headers.get("Content-Type", "video/webm"),
    }
    if "Content-Range" in resp.headers:
        response_headers["Content-Range"] = resp.headers["Content-Range"]
    if "Content-Length" in resp.headers:
        response_headers["Content-Length"] = resp.headers["Content-Length"]

    if request.method == "HEAD":
        await resp.aclose()
        await client.aclose()
        return Response(status_code=resp.status_code, headers=response_headers)

    return StreamingResponse(
        stream_content(),
        status_code=resp.status_code,
        headers=response_headers,
    )


@app.api_route("/api/proxy/image", methods=["GET", "HEAD"])
async def proxy_image(url: str):
    if not url:
        raise HTTPException(status_code=400, detail="Missing URL")

    headers = {
        "User-Agent": UA,
        "Origin": PLAYER_ORIGIN,
        "Referer": f"{PLAYER_ORIGIN}/",
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            raise HTTPException(status_code=resp.status_code, detail="Image fetch failed")
        return Response(content=resp.content, media_type=resp.headers.get("Content-Type", "image/jpeg"))


if __name__ == "__main__":
    port = 8080
    logger.info(f"Starting Video Player on http://localhost:{port}/")
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
