"""Recognize supplied samples and look up related song metadata (never fetch audio)."""
import asyncio
import json
import re
import sys
import unicodedata
from pathlib import Path
from shazamio import Shazam

def normal(value):
    return re.sub(r"[^\w]+"," ",unicodedata.normalize("NFKC",str(value)).casefold()).strip()

def track_info(track):
    # Shazam track_about returns title/subtitle and sections; also accept raw
    # iTunes-shaped metadata for future library versions.
    if isinstance(track.get("track"),dict):track=track["track"]
    title=str(track.get("trackName") or track.get("title") or "")
    artist=str(track.get("artistName") or track.get("subtitle") or track.get("artist") or "")
    album=str(track.get("collectionName") or track.get("album") or "")
    if not album:
        for section in track.get("sections") or []:
            if not isinstance(section,dict):continue
            for item in section.get("metadata") or []:
                if isinstance(item,dict) and str(item.get("title","")).casefold()=="album":
                    album=str(item.get("text") or "")
    share=track.get("share") or {}
    url=track.get("trackViewUrl") or track.get("url") or (share.get("href") if isinstance(share,dict) else "")
    return {"title":title,"artist":artist,"album":album,"url":str(url or ""),"key":str(track.get("key") or track.get("trackId") or "")}

async def recognize_matches(shazam, paths):
    matches, votes = {}, {}
    errors=[]
    for index,name in enumerate(paths[:5]):
        try:
            result=await asyncio.wait_for(shazam.recognize(name),timeout=18)
        except Exception as exc:
            errors.append(exc)
            continue
        track=(result or {}).get("track") or {}
        info=track_info(track)
        title,artist=info["title"],info["artist"]
        if not title:continue
        key=(normal(title),normal(artist))
        votes[key]=votes.get(key,0)+1
        matches.setdefault(key,{**info,"origin":"recognized","sample_indices":[]})["sample_indices"].append(index)
    if not matches:
        if errors and len(errors)==len(paths[:5]):raise errors[0]
        return []
    ranked=[matches[key] for key in sorted(matches,key=lambda key:-votes[key])][:5]
    if len(ranked)<5 and ranked[0]["artist"]:
        first=ranked[0]
        try:
            related=await asyncio.wait_for(shazam.search_tracks_via_itunes(first["title"]+" "+first["artist"],limit=6),timeout=12)
        except Exception:
            related=[]
        if isinstance(related,dict):related=related.get("results",[])
        titles={(normal(row["title"]),normal(row["artist"]),normal(row.get("album",""))) for row in ranked}
        track_keys={row["key"] for row in ranked if row.get("key")}
        for track in related if isinstance(related,list) else []:
            if not isinstance(track,dict):continue
            info=track_info(track)
            title,artist,album=info["title"],info["artist"],info["album"]
            nt,na=normal(title),normal(artist)
            base=normal(first["title"])
            if not nt or na!=normal(first["artist"]) or not (nt==base or nt.startswith(base+" ")):continue
            key=(nt,na,normal(album))
            if key in titles or (info["key"] and info["key"] in track_keys) or (nt==base and not album):continue
            # Each entry must identify a genuine distinct version or album.
            titles.add(key)
            if info["key"]:track_keys.add(info["key"])
            ranked.append({**info,"origin":"related"})
            if len(ranked)==5:break
    return ranked

async def main():
    shazam=Shazam()
    try:
        if sys.argv[1]=="--track-info":
            track_id=int(sys.argv[2])
            if not 0<track_id<10**18:raise ValueError("Invalid public track ID")
            info=track_info(await asyncio.wait_for(shazam.track_about(track_id),timeout=20))
            # Return only descriptive metadata; no preview or audio URLs.
            output={key:info[key] for key in ("title","artist","album")}
            target=Path(sys.argv[3])
        else:
            paths=[sys.argv[1],*sys.argv[3:]]
            matches=await recognize_matches(shazam,paths)
            output={"matches":matches}
            if matches:output.update(matches[0])
            target=Path(sys.argv[2])
        target.write_text(json.dumps(output,ensure_ascii=False),encoding="utf-8")
    finally:
        await shazam.close()
if __name__=="__main__":
    asyncio.run(main())
