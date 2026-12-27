import shutil, tempfile
from pathlib import Path
from urllib.parse import urlparse, quote, urljoin

from curl_cffi import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask
from yt_dlp import YoutubeDL

SITES = ("x.com", "twitter.com", "facebook.com", "fb.watch", "instagram.com", "tiktok.com")

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class Link(BaseModel):
    url: str


def check(url):
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not any(host == s or host.endswith("." + s) for s in SITES):
        raise HTTPException(400, "Link not supported")


def expand(url):
    """Turn a /share/ link into the real post link, checking every redirect."""
    check(url)
    if not urlparse(url).path.startswith("/share/"):
        return url
    for _ in range(5):
        try:
            r = requests.get(url, impersonate="chrome", allow_redirects=False, timeout=20)
        except Exception as e:
            print(e)
            break
        nxt = r.headers.get("location")
        if not nxt:
            break
        url = urljoin(url, nxt)
        check(url)
        path = urlparse(url).path
        if "login" in path:
            break
        if not path.startswith("/share/"):
            return url
    raise HTTPException(422, "Could not open that share link. Open the video, then copy its link from the address bar.")


def run(url, download=False, **extra):
    try:
        with YoutubeDL(options(**extra)) as y:
            return y.extract_info(url, download=download)
    except Exception as e:
        host = urlparse(url).hostname.lower()
        if not (host == "x.com" or host.endswith((".x.com", "twitter.com"))):
            raise
        print("retrying X another way:", e)
        extra["extractor_args"] = {"twitter": {"api": ["syndication"]}}
        with YoutubeDL(options(**extra)) as y:
            return y.extract_info(url, download=download)


def options(**extra):
    return {
        "quiet": True,
        "noplaylist": True,
        "playlist_items": "1",
        # only these sites, so a redirect can't send the server elsewhere
        "allowed_extractors": ["twitter.*", "facebook.*", "instagram.*", "tiktok.*", r"vm\.tiktok.*"],
        "socket_timeout": 20,
        **extra,
    }


@app.get("/")
def home():
    return {"ok": True}


@app.post("/api")
def info(link: Link, request: Request):
    url = expand(link.url)
    try:
        run(url)
    except Exception as e:
        print(e)
        raise HTTPException(422, f"Could not read that video: {str(e)[:300]}")
    base = str(request.base_url).replace("http://", "https://")
    return {"download_url": f"{base}file?url={quote(url, safe='')}"}


@app.get("/file")
def file(url: str):
    check(url)
    folder = tempfile.mkdtemp()
    try:
        run(
            url,
            download=True,
            format="b[ext=mp4][height<=720]/bv*[height<=720]+ba/b",
            merge_output_format="mp4",
            outtmpl=f"{folder}/%(id)s.%(ext)s",
            max_filesize=100 * 1024 * 1024,
        )
        path = next(p for p in Path(folder).iterdir() if p.suffix != ".part")
    except Exception as e:
        print(e)
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(422, f"Could not download that video: {str(e)[:300]}")
    return FileResponse(path, filename=f"saveclip-{path.name}",
                        background=BackgroundTask(shutil.rmtree, folder, ignore_errors=True))
