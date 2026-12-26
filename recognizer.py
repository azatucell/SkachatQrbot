"""Recognize only the supplied audio samples. Return actual distinct results, no fabricated candidates."""
import asyncio
import json
import sys
from pathlib import Path
from shazamio import Shazam

async def main():
    paths = [sys.argv[1], *sys.argv[3:]]
    matches = []
    seen = set()
    shazam = Shazam()
    for name in paths[:5]:
        result = await shazam.recognize(name)
        track = result.get("track") or {}
        title, artist = str(track.get("title") or ""), str(track.get("subtitle") or "")
        key = (title.casefold(), artist.casefold())
        if title and key not in seen:
            seen.add(key)
            matches.append({"title": title, "artist": artist, "url": str(track.get("url") or "")})
    output = {"matches": matches}
    if matches:
        output.update(matches[0])
    Path(sys.argv[2]).write_text(json.dumps(output,ensure_ascii=False),encoding="utf-8")
if __name__ == "__main__":
    asyncio.run(main())
