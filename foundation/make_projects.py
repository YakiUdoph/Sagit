"""Build the Kdenlive test projects used by the foundation test.

Usage: python make_projects.py SET_FOLDER OUTPUT_FOLDER [layout.json]

The project format follows the sample projects in KDE's own repository
(document version 1.1). Kdenlive 26.12.0 is used to verify and render the result.
"""
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from xml.sax.saxutils import escape

FPS = 30
WIDTH, HEIGHT = 1080, 1920
# Name of an installed Kdenlive profile. Kdenlive needs this name as well as the
# <profile> element: if it is empty, Kdenlive ignores both and uses its default.
PROFILE = "vertical_hd_30"

# Two camera cards. Different clips share a name across cards, as real cameras do.
DEFAULT_LAYOUT = {
    "files": {
        "card1/VID_0001.mp4": "A1.mp4",
        "card1/VID_0002.mp4": "A2.mp4",
        "card1/VID_0003.mp4": "A3.mp4",
        "card1/VID_0006.mp4": "A6.mp4",
        "card1/VID_0008.mp4": "A8.mp4",
        "card2/VID_0001.mp4": "A9.mp4",
        "card2/VID_0002.mp4": "A4.mp4",
        "card2/VID_0004.mp4": "A5.mp4",
        "card2/VID_0006.mp4": "A7.mp4",
    },
    # name -> [clip, first frame, length in frames]
    "edits": {
        "garden": [
            ["card1/VID_0001.mp4", 30, 90],
            ["card1/VID_0002.mp4", 60, 120],
            ["card1/VID_0003.mp4", 45, 90],
            ["card1/VID_0006.mp4", 15, 90],
            ["card1/VID_0008.mp4", 120, 120],
        ],
        "notebook": [
            ["card1/VID_0003.mp4", 120, 90],
            ["card2/VID_0002.mp4", 45, 120],
            ["card1/VID_0008.mp4", 300, 90],
            ["card1/VID_0001.mp4", 150, 90],
        ],
    },
}


def tc(frame):
    ms = round(frame * 1000 / FPS)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def kdenlive_hash(path):
    """MD5 as Kdenlive computes it: whole file under 2 MB, else first and last 1 MB."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        if size > 2_000_000:
            data = f.read(1_000_000)
            f.seek(size - 1_000_000)
            data += f.read()
        else:
            data = f.read()
    return hashlib.md5(data).hexdigest()


def prop(name, value=""):
    return f'<property name="{escape(name)}">{escape(str(value))}</property>'


def chain(cid, bin_id, rel, frames, path, timeline, proxy=None):
    rows = [
        prop("length", frames), prop("eof", "pause"), prop("resource", proxy or rel),
        prop("mlt_service", "avformat-novalidate" if timeline else "avformat"),
        prop("seekable", 1), prop("audio_index", -1), prop("video_index", 0),
        prop("mute_on_pause", 0), prop("kdenlive:clipname", Path(rel).name),
        prop("kdenlive:clip_type", 0), prop("kdenlive:folderid", -1),
        prop("kdenlive:id", bin_id), prop("kdenlive:file_size", path.stat().st_size),
        prop("kdenlive:file_hash", kdenlive_hash(path)),
    ]
    if proxy:
        rows += [
            prop("kdenlive:proxy", proxy), prop("kdenlive:originalurl", rel),
            prop("kdenlive:original.resource", rel),
            prop("kdenlive:original.mlt_service", "avformat-novalidate"),
        ]
    if timeline:
        rows += [prop("set.test_audio", 1), prop("set.test_image", 0)]
    return f'<chain id="{cid}" out="{tc(frames - 1)}">' + "".join(rows) + "</chain>"


def make_project(folder, name, shots, frames_of, proxies=None, title=None):
    """Write folder/name.kdenlive. shots: [clip, first frame, length]."""
    proxies = proxies or {}
    total = sum(s[2] for s in shots)
    uid = "{" + "-".join(
        hashlib.md5(name.encode()).hexdigest()[a:b]
        for a, b in ((0, 8), (8, 12), (12, 16), (16, 20), (20, 32))) + "}"
    clips = list(dict.fromkeys(s[0] for s in shots))
    ids = {c: i + 4 for i, c in enumerate(clips)}
    out = ["<?xml version='1.0' encoding='utf-8'?>",
           '<mlt LC_NUMERIC="C" producer="main_bin" version="7.43.0" root="">',
           f'<profile frame_rate_num="{FPS}" frame_rate_den="1" width="{WIDTH}" height="{HEIGHT}" '
           'progressive="1" sample_aspect_num="1" sample_aspect_den="1" display_aspect_num="9" '
           'display_aspect_den="16" colorspace="709" description="Vertical HD 30 fps"/>',
           f'<producer id="black" in="00:00:00.000" out="{tc(total - 1)}">'
           + prop("length", 2147483647) + prop("eof", "continue") + prop("resource", "black")
           + prop("aspect_ratio", 1) + prop("mlt_service", "color")
           + prop("kdenlive:playlistid", "black_track") + prop("mlt_image_format", "rgba")
           + prop("set.test_audio", 0) + "</producer>"]
    for c in clips:
        out.append(chain(f"t{ids[c]}", ids[c], c, frames_of[c], folder / c, True, proxies.get(c)))
    out.append('<playlist id="a0">' + prop("kdenlive:audio_track", 1) + "</playlist>"
               '<playlist id="a1">' + prop("kdenlive:audio_track", 1) + "</playlist>"
               '<tractor id="audio1" in="00:00:00.000">' + prop("kdenlive:audio_track", 1)
               + prop("kdenlive:trackheight", 67) + prop("kdenlive:timeline_active", 1)
               + '<track hide="video" producer="a0"/><track hide="video" producer="a1"/></tractor>')
    entries = "".join(
        f'<entry producer="t{ids[c]}" in="{tc(a)}" out="{tc(a + n - 1)}">'
        + prop("kdenlive:id", ids[c]) + "</entry>" for c, a, n in shots)
    out.append(f'<playlist id="v0">{entries}</playlist><playlist id="v1"/>'
               f'<tractor id="video1" in="00:00:00.000" out="{tc(total - 1)}">'
               + prop("kdenlive:trackheight", 67) + prop("kdenlive:timeline_active", 1)
               + '<track hide="audio" producer="v0"/><track hide="audio" producer="v1"/></tractor>')
    tracks = '<track producer="black"/><track producer="audio1"/><track producer="video1"/>'
    blends = [("mix", 1), ("qtblend", 2)]
    if title:
        text, font, start, length = title
        xml = (f'<kdenlivetitle duration="{length}" LC_NUMERIC="C" width="{WIDTH}" height="{HEIGHT}" out="{length - 1}">'
               f'<item type="QGraphicsTextItem" z-index="0"><position x="140" y="860"><transform>1,0,0,0,1,0,0,0,1</transform></position>'
               f'<content line-spacing="0" shadow="0;#64000000;3;3;3" font-underline="0" box-height="150" font="{font}" letter-spacing="0" '
               'font-pixel-size="110" font-italic="0" typewriter="0;2;1;0;0" alignment="4" font-weight="400" box-width="800" '
               f'font-color="255,255,255,255">{escape(text)}</content></item>'
               f'<startviewport rect="0,0,{WIDTH},{HEIGHT}"/><endviewport rect="0,0,{WIDTH},{HEIGHT}"/>'
               '<background color="0,0,0,0"/></kdenlivetitle>')
        title_props = (prop("length", length) + prop("eof", "pause") + prop("resource") + prop("progressive", 1)
                       + prop("aspect_ratio", 1) + prop("seekable", 1) + prop("mlt_service", "kdenlivetitle")
                       + prop("kdenlive:clipname", "Title") + prop("kdenlive:clip_type", 2) + prop("kdenlive:folderid", -1)
                       + prop("kdenlive:id", 90) + prop("force_reload", 0) + prop("meta.media.width", WIDTH)
                       + prop("meta.media.height", HEIGHT) + prop("xmldata", xml))
        out.append(f'<producer id="title" in="00:00:00.000" out="{tc(length - 1)}">{title_props}</producer>'
                   f'<playlist id="v2"><blank length="{tc(start)}"/><entry producer="title" in="00:00:00.000" '
                   f'out="{tc(length - 1)}">' + prop("kdenlive:id", 90) + '</entry></playlist><playlist id="v3"/>'
                   f'<tractor id="video2" in="00:00:00.000" out="{tc(total - 1)}">' + prop("kdenlive:trackheight", 67)
                   + prop("kdenlive:timeline_active", 1)
                   + '<track hide="audio" producer="v2"/><track hide="audio" producer="v3"/></tractor>')
        tracks += '<track producer="video2"/>'
        blends.append(("qtblend", 3))
    sp = "kdenlive:sequenceproperties."
    out.append(f'<tractor id="sequence" in="00:00:00.000" out="{tc(total - 1)}">'
               + prop("kdenlive:duration", tc(total)) + prop("kdenlive:maxduration", total)
               + prop("kdenlive:clipname", name) + prop("kdenlive:uuid", uid)
               + prop("kdenlive:producer_type", 17) + prop("kdenlive:id", 3) + prop("kdenlive:clip_type", 0)
               + prop("kdenlive:folderid", 2) + prop(sp + "activeTrack", 2) + prop(sp + "documentuuid", uid)
               + prop(sp + "hasAudio", 0) + prop(sp + "hasVideo", 1) + prop(sp + "tracksCount", len(blends))
               + prop(sp + "groups", "[]") + prop(sp + "guides", "[]") + tracks)
    for i, (svc, b) in enumerate(blends):
        out.append(f'<transition id="tr{i}">' + prop("a_track", 0) + prop("b_track", b) + prop("mlt_service", svc)
                   + (prop("sum", 1) + prop("accepts_blanks", 1) if svc == "mix" else prop("compositing", 0) + prop("distort", 0))
                   + prop("internal_added", 237) + prop("always_active", 1) + "</transition>")
    out.append("</tractor>")
    for c in clips:
        out.append(chain(f"b{ids[c]}", ids[c], c, frames_of[c], folder / c, False, proxies.get(c)))
    dp = "kdenlive:docproperties."
    docprops = {"activetimeline": uid, "documentid": int(hashlib.md5(name.encode()).hexdigest()[:10], 16),
                "enableproxy": 1 if proxies else 0, "generateproxy": 0, "kdenliveversion": "26.12.0",
                "opensequences": uid, "profile": PROFILE, "uuid": uid, "version": "1.1"}
    out.append('<playlist id="main_bin">' + prop("kdenlive:folder.-1.2", "Sequences")
               + "".join(prop(dp + k, v) for k, v in docprops.items()) + prop("xml_retain", 1)
               + f'<entry producer="sequence" in="00:00:00.000" out="{tc(total - 1)}"/>'
               + "".join(f'<entry producer="b{ids[c]}" in="00:00:00.000" out="{tc(frames_of[c] - 1)}"/>' for c in clips)
               + "</playlist>")
    out.append(f'<tractor id="project" in="00:00:00.000" out="{tc(total - 1)}">' + prop("kdenlive:projectTractor", 1)
               + f'<track producer="sequence" in="00:00:00.000" out="{tc(total - 1)}"/></tractor></mlt>')
    target = folder / f"{name}.kdenlive"
    target.write_text("\n".join(out), encoding="utf-8", newline="\n")
    return target


def frame_count(path):
    import subprocess
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                        "stream=nb_read_packets", "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return int(r.stdout.strip().strip(","))


def main():
    source, output = Path(sys.argv[1]), Path(sys.argv[2])
    layout = json.loads(Path(sys.argv[3]).read_text()) if len(sys.argv) > 3 else DEFAULT_LAYOUT
    frames = {}
    for rel, src in layout["files"].items():
        dst = output / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copyfile(source / src, dst)
        frames[rel] = frame_count(dst)
    for name, shots in layout["edits"].items():
        for clip, start, length in shots:
            assert start + length <= frames[clip], (name, clip, start, length, frames[clip])
        print(make_project(output, name, shots, frames), sum(s[2] for s in shots), "frames")
    (output / "layout.json").write_text(json.dumps({**layout, "frames": frames}, indent=1))


if __name__ == "__main__":
    main()
