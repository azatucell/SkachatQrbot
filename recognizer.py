"""Optional recognition is isolated from the main process."""
import asyncio
import json
import sys
from pathlib import Path


async def main():
    from shazamio import Shazam
    result = await Shazam().recognize(sys.argv[1])
    track = result.get("track") or {}
    Path(sys.argv[2]).write_text(json.dumps({
        "title": str(track.get("title", "")),
        "artist": str(track.get("subtitle", "")),
    }, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
