# 0011 — The MCP tool's transcripts are kept on the DAS, with a local copy

Date: 2026-12-28

## Context
The MCP tool forgot every video after 20 more or a restart. Aaron wants the transcripts
kept on the DAS (the mini PC downstairs), sorted, and findable without the link. The DAS
can be off.

## Decision
`library.py` saves each transcript once per video id on this PC, in a folder per channel,
and a background thread copies new ones to `D:\YouTube Transcripts` over ssh. Reading and
searching use only the local copy. A saved video is served from it, not from YouTube.
Search is a plain scan of the files; no index, no model.

## Consequences
- The tool answers and searches with the DAS off, and saves YouTube requests.
- The text exists twice (about 50 KB per hour of video).
- A file deleted only on the DAS stays findable here and is not copied again.
- Titles and channel names are untrusted: they become safe file names, and reach the DAS
  on stdin, never on a command line.
