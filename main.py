import shutil, tempfile
from pathlib import Path
from urllib.parse import urlparse, quote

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
    check(link.url)
    try:
        with YoutubeDL(options()) as y:
            y.extract_info(link.url, download=False)
    except Exception as e:
        print(e)
        raise HTTPException(422, f"Could not read that video: {str(e)[:300]}")
    base = str(request.base_url).replace("http://", "https://")
    return {"download_url": f"{base}file?url={quote(link.url, safe='')}"}


@app.get("/file")
def file(url: str):
    check(url)
    folder = tempfile.mkdtemp()
    try:
        opts = options(
            format="b[ext=mp4][height<=720]/bv*[height<=720]+ba/b",
            merge_output_format="mp4",
            outtmpl=f"{folder}/%(id)s.%(ext)s",
            max_filesize=100 * 1024 * 1024,
        )
        with YoutubeDL(opts) as y:
            y.download([url])
        path = next(p for p in Path(folder).iterdir() if p.suffix != ".part")
    except Exception as e:
        print(e)
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(422, f"Could not download that video: {str(e)[:300]}")
    return FileResponse(path, filename=f"saveclip-{path.name}",
                        background=BackgroundTask(shutil.rmtree, folder, ignore_errors=True))
