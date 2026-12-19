"""Import a single public YouTube audio track without browser credentials."""
import json
import re
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

INVALID = "Paste a link to one YouTube video, such as youtube.com/watch?v=… or youtu.be/…."


def video_url(value):
    """Keep only the video identifier. Ignore playlists, timestamps and sharing parameters."""
    if not isinstance(value, str) or not 1 <= len(value) <= 4096:
        raise ValueError(INVALID)
    value = value.strip()
    try:
        url = urlsplit(value if "://" in value else "https://" + value)
    except ValueError:
        raise ValueError(INVALID) from None
    host = url.netloc.lower()
    if url.scheme not in ("http", "https"):
        raise ValueError(INVALID)
    video = ""
    if host in {"youtu.be", "www.youtu.be"}:
        video = url.path.strip("/")
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if url.path.rstrip("/") == "/watch":
            video = parse_qs(url.query).get("v", [""])[0]
        else:
            match = re.fullmatch(r"/(?:shorts|embed|live)/([^/]+)/?", url.path)
            if match:
                video = match[1]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", video):
        raise ValueError(INVALID)
    return "https://www.youtube.com/watch?v=" + video


def fetch_audio(value, destination, seconds):
    url = video_url(value)
    command = [
        sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-plugin-dirs",
        "--no-cache-dir", "--js-runtimes", "node", "--no-playlist",
        "--no-progress", "--no-simulate", "--encoding", "utf-8", "--fixup", "never",
        "--socket-timeout", "15", "--retries", "1", "--extractor-retries", "1",
        "--fragment-retries", "1", "--max-filesize", "300M",
        "--match-filters", f"duration >= 1 & duration <= {seconds} & !is_live & !is_upcoming",
        "--format", "bestaudio[ext=webm]/bestaudio[ext=m4a]/bestaudio",
        "--print", "after_move:%(title)j", "--output", destination.name, "--", url,
    ]
    try:
        result = subprocess.run(command, cwd=destination.parent, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=180,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ValueError("YouTube timed out. Try again or load an audio file.") from None
    if result.returncode:
        detail = result.stderr.lower()
        if "sign in" in detail or "private video" in detail or "members-only" in detail:
            raise ValueError("YouTube requires sign-in for this request. Load an audio file instead.")
        if "unavailable" in detail or "not available" in detail:
            raise ValueError("YouTube didn't make this audio available. Try another public video or load a file.")
        raise ValueError("YouTube import failed. Check your connection and try another link or a local file.")
    if not destination.is_file() or destination.stat().st_size > 300 * 1024**2:
        raise ValueError("Choose a recorded video between 1 second and 10 minutes with audio under 300 MB.")
    try:
        title = json.loads(result.stdout.strip())
    except ValueError:
        title = None
    return title if isinstance(title, str) and title else "YouTube audio"
