# YouTube transcripts for the local models (MCP)

`mcp_server.py` lets the local models on the MainPC (chat page, voice app) read a YouTube video: paste a link, the
model calls `youtube_transcript(url, part)` and writes the summary itself. No paid API, no GitHub issue. Every transcript is
kept, and `find_saved_videos(query)` finds it again without the link.

- The answer starts with title, link, channel, length and where the text comes from. `[m:ss]` marks are times in the video.
- A long transcript comes in parts of 24,000 characters ("Part 1 of 4"), because the chat page cuts a tool answer at
  30,000. The last 20 videos stay in memory, so later parts and follow-up questions do not ask YouTube again.
- Captions first, English (yours or YouTube's own). A video without them: the tool says so. It does not transcribe that;
  queue the video in ContentSummarizer.
- YouTube refuses the captions ("too many requests"): the MainPC transcribes the audio (`bin/pete-transcribe` over ssh, as
  the queue does; English speech only, no times) and the answer says so. It runs on the processor, so the models on the
  cards stay loaded: 31 minutes of video took 2.5 minutes (2026-12-28). One video at a time.
- After 200 s the tool answers "not ready yet" and works on; the next call with the same link gets the text. The chat page
  ends a call at 240 s (`call_timeout_s` in llm-harness `ui/mcp-servers.json`). A restart of the tool forgets the job; ask again.

`youtube_search(query, sort)` searches YouTube itself (yt-dlp, no key): ten videos with title, channel, link, views and
length. `sort=views` puts the most watched first, picked among YouTube's 30 best matches, not among all of YouTube.

## The saved transcripts (`library.py`)
- On the DAS: `D:\YouTube Transcripts\<channel>\<published> <title> [<video id>].txt`, plain text, one file per video. The top
  of the file has title, link, channel, length, dates and where the text came from.
- This PC keeps the same files in `%LOCALAPPDATA%\ContentSummarizer\youtube-transcripts`. Reading and searching use only
  these, so both work with the DAS off, and a saved video is read again without asking YouTube.
- New files go to the DAS in the background, over ssh (`downstairs-hdd`), checked by hash. With the DAS off they wait and are
  tried again every 10 minutes. `on-das.txt` in the local folder lists the ids that made it. Nothing on the DAS is
  overwritten or deleted; a file you rename or move inside the folder is recognized by its `[video id].txt` ending.
- To forget a video, delete its file in both places. To fetch it anew (say, captions instead of the audio text), do the
  same, take its id out of `on-das.txt`, and restart the tool.
- The queue's own transcripts (`<summary folder>/transcripts/`, decision 0008) are not part of this library.

## Where it runs
- The mini PC, port 8797, started by the task "ContentSummarizer MCP" (`mcp-task-setup.ps1`, once, no admin). Aaron must
  be signed in, as for the other services. Log: `%LOCALAPPDATA%\ContentSummarizer\mcp-server.log`.
- It answers only this PC and the MainPC (`ALLOWED` in the code), and only with the token.
- No firewall rule of its own: the MainPC gets in through Windows' "python.exe" rule for the Python 3.12.13 that the venv
  uses. If the tool disappears from the chat page while the board says it is up, that Python has moved: allow TCP 8797
  from 192.168.0.227 (Private) in an admin PowerShell.
- Token: `%LOCALAPPDATA%\ContentSummarizer\mcp-token`, made at the first start. Copy it, without printing it, to
  `%LOCALAPPDATA%\strata-harness\content-summarizer-token` on the MainPC. The entry that uses it is `content-summarizer`
  in llm-harness `ui/mcp-servers.json`.
- Many videos failing at once usually means yt-dlp is out of date:
  `uv pip install -U yt-dlp --python .venv\Scripts\python.exe`.
