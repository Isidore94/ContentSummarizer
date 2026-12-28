"""The saved YouTube transcripts: one .txt per video, in a folder per channel.

This PC keeps a copy that every read and search uses; ``sync_forever`` copies the
new ones to the DAS, which may be off. Titles and channels are untrusted: they reach
the DAS on stdin, never on a command line. Nothing there is overwritten or deleted.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
import subprocess
import threading
from pathlib import Path

import app_config

DAS_HOST = "downstairs-hdd"
DAS_ROOT = r"D:\YouTube Transcripts"
SYNC_TIMEOUT_S = 120
RETRY_S = 600
MAX_HITS = 10

log = logging.getLogger("library")

_lock = threading.Lock()
_new = threading.Event()

_BAD_CHARS = re.compile(r'[<>:"/\\|?*]')
_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)\s*(\.|$)", re.I)
_VIDEO_FILE = re.compile(r"\[([A-Za-z0-9_-]{11})\]\.txt$")
# Words of a question that say nothing about the video.
_FILLER = set("a about an and at by for from i in is it me my of on or saved says that the this "
              "to video videos was watched what where which who with youtube".split())


def root() -> Path:
    return app_config.data_dir() / "youtube-transcripts"


def safe_name(text: str | None, limit: int, fallback: str) -> str:
    """A Windows file or folder name; the DAS is one, whatever this runs on."""
    text = _BAD_CHARS.sub(" ", text or "")
    # Drops control and invisible characters, such as those that reverse the text.
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    text = " ".join(text.split()).lstrip(". ")
    # NTFS counts UTF-16 units: an emoji is two.
    text = text.encode("utf-16-le")[:limit * 2].decode("utf-16-le", "ignore").rstrip(". ")
    if _RESERVED.match(text):
        text = f"_{text}"
    return text or fallback


def _files() -> list[tuple[str, Path]]:
    """(video id, file) of every saved transcript."""
    return [(match[1], path) for path in root().glob("*/*.txt")
            if (match := _VIDEO_FILE.search(path.name))]


def load(video_id: str) -> tuple[str, str] | None:
    """(header, transcript) of a saved video."""
    for found, path in _files():
        if found == video_id:
            header, _, text = path.read_text(encoding="utf-8", errors="replace").partition("\n\n")
            if text.strip():
                return header, text.strip()
    return None


def save(meta: dict, video_id: str, header: str, text: str) -> None:
    """Keep a transcript, unless this video has a readable one already."""
    with _lock:
        if load(video_id):
            return
        day = meta.get("upload_date")
        day = f"{day[:4]}-{day[4:6]}-{day[6:]}" if day else "undated"
        folder = root() / safe_name(meta.get("channel"), 60, "Unknown channel")
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{day} {safe_name(meta['title'], 80, 'Untitled')} [{video_id}].txt"
        path = next((old for found, old in _files() if found == video_id), path)  # a damaged one
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(f"{header}\n\n{text.strip()}\n".encode("utf-8", "replace"))
        os.replace(tmp, path)
    _new.set()


def _search_words(query: str) -> list[str]:
    words = []
    for word in re.findall(r"\w+", query.casefold()):
        if word in _FILLER or (len(word) == 1 and word.isascii() and word.isalpha()):
            continue  # the "s" of "what's" would match everything
        # Matched as the start of a word, so "rate" finds "rates" too.
        if len(word) > 6 and word.endswith("ies"):
            word = word[:-3]
        elif len(word) > 3 and re.search("[^s]s$", word) and word != "news":
            word = word[:-1]
        words.append(word)
    return list(dict.fromkeys(words))


def _snippet(text: str, pattern: re.Pattern) -> str:
    match = pattern.search(text)
    if not match:
        return ""
    return " ".join(text[max(0, match.start() - 100):match.end() + 140].split())


def find(query: str) -> tuple[int, list[dict]]:
    """(how many videos are saved, the best matches); no words to look for: the newest.

    Each match says how many of the ``words`` it has; 0 words means the newest list.
    """
    # ponytail: reads every file per search; an sqlite FTS index when that takes seconds
    words = _search_words(query)
    patterns = {w: re.compile(rf"\b{re.escape(w)}", re.I) for w in words}
    files, hits = _files(), []
    for _, path in files:
        try:
            header, _, text = path.read_text(encoding="utf-8", errors="replace").partition("\n\n")
            saved_at = path.stat().st_mtime
        except OSError:
            continue  # being moved or removed by hand
        fields = dict(line.split(": ", 1) for line in header.splitlines() if ": " in line)
        name = f"{fields.get('Title', '')} {fields.get('Channel', '')}"
        in_name = [w for w in words if patterns[w].search(name)]
        in_text = [w for w in words if patterns[w].search(text)]
        found = set(in_name) | set(in_text)
        if words and not found:
            continue
        hits.append({
            "fields": fields, "matched": len(found), "words": len(words),
            "snippet": _snippet(text, patterns[max(in_text, key=len)]) if in_text else "",
            "rank": (len(found), len(in_name), saved_at),
        })
    hits.sort(key=lambda hit: hit["rank"], reverse=True)
    return len(files), hits[:MAX_HITS]


# ---- the DAS ----

# Fixed text. The folder, file name, content and hash come in on stdin, as base64 lines.
_STORE = (
    "$ErrorActionPreference='Stop'; "
    "function Read-Part { ,[Convert]::FromBase64String([Console]::In.ReadLine()) }; "
    "$u=[Text.Encoding]::UTF8; "
    "$root=$u.GetString((Read-Part)); $folder=Join-Path $root $u.GetString((Read-Part)); "
    "$name=$u.GetString((Read-Part)); $tail=$u.GetString((Read-Part)); "
    "$hash=$u.GetString((Read-Part)); $data=Read-Part; "
    "[void][IO.Directory]::CreateDirectory($root); "
    # Also a file that was renamed or moved to another folder of the library.
    "foreach ($f in [IO.Directory]::EnumerateFiles($root,'*.txt','AllDirectories')) "
    "{ if ($f.EndsWith($tail,[StringComparison]::Ordinal)) { 'HAVE'; exit 0 } }; "
    "[void][IO.Directory]::CreateDirectory($folder); "
    "$file=[IO.Path]::Combine($folder,$name); $part=$file+'.part'; "
    "[IO.File]::WriteAllBytes($part,$data); "
    "if ((Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -ne $hash) { 'BAD'; exit 0 }; "
    "[IO.File]::Move($part,$file); 'SAVED'"  # Move fails when the name was taken meanwhile
)


def _copy_to_das(video_id: str, path: Path) -> None:
    data = path.read_bytes()
    parts = [DAS_ROOT, path.parent.name, path.name, f"[{video_id}].txt",
             hashlib.sha256(data).hexdigest(), data]
    lines = [base64.b64encode(p if isinstance(p, bytes) else p.encode("utf-8")) for p in parts]
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", DAS_HOST, _STORE],
        input=b"\n".join(lines) + b"\n", capture_output=True, timeout=SYNC_TIMEOUT_S)
    answer = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode == 255:
        raise ConnectionError("the DAS did not answer")
    if proc.returncode or answer not in ("SAVED", "HAVE"):
        raise OSError(f"the DAS refused it (exit {proc.returncode}, {answer[:20]!r})")


def sync() -> None:
    """Copy what the DAS does not have yet; the ids that made it are in on-das.txt."""
    done_file = root() / "on-das.txt"
    done = set(done_file.read_text(encoding="utf-8").split()) if done_file.exists() else set()
    for video_id, path in _files():
        if video_id in done:
            continue
        try:
            _copy_to_das(video_id, path)
        except (ConnectionError, subprocess.TimeoutExpired) as exc:
            log.warning("%s; the copies wait here", type(exc).__name__)
            return
        except OSError as exc:  # this one only
            log.warning("%s: not copied to the DAS: %s", video_id, exc)
            continue
        with done_file.open("a", encoding="utf-8") as fh:
            fh.write(f"{video_id}\n")
        log.info("%s: on the DAS", video_id)


def sync_forever() -> None:
    while True:
        _new.clear()
        try:
            sync()
        except Exception:  # noqa: BLE001 - the next round tries again
            log.exception("copying to the DAS failed")
        _new.wait(RETRY_S)
