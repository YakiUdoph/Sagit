"""Read, check and repair a Kdenlive project file. Never runs or opens anything it names."""
import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

MAX_BYTES = 20_000_000
MEDIA = ("avformat", "avformat-novalidate")
SERVICES = {
    "producer": {"color", "colour", "kdenlivetitle", *MEDIA},
    "chain": set(MEDIA),
    "filter": {"volume", "panner", "audiolevel"},   # Kdenlive's own internal filters
    "transition": {"mix", "qtblend"},
}
PROFILE_KEYS = ("width", "height", "frame_rate_num", "frame_rate_den", "progressive",
                "sample_aspect_num", "sample_aspect_den", "display_aspect_num", "display_aspect_den", "colorspace")


class ProjectError(Exception):
    """A problem to show the editor. code is for tests, the message is for people."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def get(e, name, default=None):
    for p in e.findall("property"):
        if p.get("name") == name:
            return p.text or ""
    return default


def put(e, name, value):
    for p in e.findall("property"):
        if p.get("name") == name:
            p.text = str(value)
            return
    ET.SubElement(e, "property", name=name).text = str(value)


def drop(e, test):
    for p in [p for p in e.findall("property") if test(p.get("name", ""))]:
        e.remove(p)


def kdenlive_hash(path):
    """MD5 as Kdenlive stores it: the whole file up to 2 MB, else the first and last 1 MB."""
    path = Path(path)
    size = path.stat().st_size
    with open(path, "rb") as f:
        if size <= 2_000_000:
            return hashlib.md5(f.read()).hexdigest()
        data = f.read(1_000_000)
        f.seek(size - 1_000_000)
        return hashlib.md5(data + f.read()).hexdigest()


def safe_path(raw, root):
    """A media path as written in the project -> a clean path relative to the project folder."""
    text = raw.replace("\\", "/")
    base = (root or "").replace("\\", "/").rstrip("/")
    if base and text.startswith(base + "/"):
        text = text[len(base) + 1:]
    parts = PurePosixPath(text).parts
    if (not text or text.startswith(("/", "~")) or ":" in text or "|" in text or ".." in parts
            or any(ord(c) < 32 for c in text) or text.startswith("-")):
        raise ProjectError("unsafe-path", "This project uses a file outside its own folder. Sagit did not open it.")
    return str(PurePosixPath(*parts))


def read_profiles(folder):
    """Kdenlive's installed profiles: name -> values."""
    out = {}
    for f in Path(folder).iterdir():
        if f.is_file():
            rows = dict(line.strip().split("=", 1) for line in f.read_text("utf-8", "replace").splitlines() if "=" in line)
            if "width" in rows:
                out[f.name] = rows
    return out


class Project:
    def __init__(self, path, profiles):
        data = Path(path).read_bytes()
        if len(data) > MAX_BYTES:
            raise ProjectError("too-large", "This project file is too large to check safely.")
        damaged = ProjectError("damaged", "This project file is damaged and cannot be read. Sagit changed nothing.")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise damaged from None
        if "\0" in text:
            raise damaged
        if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.I):
            raise ProjectError("unsafe-xml", "This project file contains declarations Kdenlive never writes. Sagit did not open it.")
        try:
            self.root = ET.fromstring(text)
        except ET.ParseError:
            raise damaged from None
        self.bin = next((p for p in self.root.findall("playlist") if p.get("id") == "main_bin"), None)
        if self.root.tag != "mlt" or self.bin is None:
            raise damaged
        self._check_profile(profiles)
        self._check_services()
        self._read_clips()
        self._read_shots()

    def _check_profile(self, profiles):
        """Kdenlive stores the profile twice. If either copy is unusable it may quietly use its default."""
        def bad(why):
            return ProjectError("profile", f"Sagit cannot read this project's video profile: {why}. Kdenlive may replace it "
                                "with its default size and frame rate, so Sagit stopped. Open the project in Kdenlive, set the "
                                "profile in Project Settings, save it and try again.")
        e = self.root.find("profile")
        name = (get(self.bin, "kdenlive:docproperties.profile") or "").strip()
        if e is None:
            raise bad("the profile section is missing")
        if not name:
            raise bad("the profile name is empty")
        try:
            values = {k: int(e.get(k)) for k in PROFILE_KEYS}
        except (TypeError, ValueError):
            raise bad("the profile section is incomplete") from None
        if min(values["width"], values["height"], values["frame_rate_num"], values["frame_rate_den"]) <= 0 \
                or max(values["width"], values["height"]) > 8192:
            raise bad("its size or frame rate is not valid")
        known = profiles.get(name)
        if known is None:
            raise bad("its profile is not one of Kdenlive's installed profiles")
        if any(int(known.get(k, -1)) != values[k] for k in PROFILE_KEYS):
            raise bad("its two profile records disagree")
        self.profile, self.width, self.height = name, values["width"], values["height"]
        self.fps = values["frame_rate_num"] / values["frame_rate_den"]

    def _check_services(self):
        for e in self.root.iter():
            if e.tag == "consumer":
                raise ProjectError("unsafe-xml", "This project file contains an output instruction. Sagit did not open it.")
            if e.tag in SERVICES:
                service = get(e, "mlt_service", "")
                if service not in SERVICES[e.tag]:
                    raise ProjectError("unsupported", f"This project uses a feature Sagit does not support yet ({e.tag}: "
                                       f"{service[:40] or 'unnamed'}).")
            elif e.tag not in ("mlt", "profile", "property", "playlist", "entry", "blank", "tractor", "track", "multitrack"):
                raise ProjectError("unsupported", f"This project uses a feature Sagit does not support yet ({e.tag[:40]}).")

    def _read_clips(self):
        """media: element id -> bin id. clips: bin id -> source path, proxy and stored file details."""
        base = self.root.get("root")
        self.media, self.clips = {}, {}
        for e in self.root.iter():
            if e.tag not in ("chain", "producer") or get(e, "mlt_service") not in MEDIA:
                continue
            resource, proxy = get(e, "resource", ""), get(e, "kdenlive:proxy", "")
            original = get(e, "kdenlive:originalurl", "")
            uses_proxy = proxy not in ("", "-")
            source = safe_path(original if uses_proxy and original else resource, base)
            bin_id = get(e, "kdenlive:id", "")
            self.media[e.get("id")] = bin_id
            clip = self.clips.setdefault(bin_id, {"path": source, "proxy": None, "hash": None, "size": None})
            if clip["path"] != source:
                raise ProjectError("damaged", "Two records of the same clip point to different files.")
            clip["proxy"] = clip["proxy"] or (proxy if uses_proxy else None)
            clip["hash"] = clip["hash"] or get(e, "kdenlive:file_hash")
            clip["size"] = clip["size"] or get(e, "kdenlive:file_size")

    def _frames(self, value):
        try:
            if ":" in value:
                h, m, s = value.split(":")
                return round((int(h) * 3600 + int(m) * 60 + float(s)) * self.fps)
            return int(value)
        except (ValueError, AttributeError):
            raise ProjectError("damaged", "This project has a clip position Sagit cannot read.") from None

    def _read_shots(self):
        tracks = []
        for p in self.root.findall("playlist"):
            if p is self.bin or get(p, "kdenlive:audio_track"):
                continue
            shots, at = [], 0
            for e in p:
                if e.tag == "blank":
                    at += self._frames(e.get("length"))
                elif e.tag == "entry":
                    start, end = self._frames(e.get("in")), self._frames(e.get("out"))
                    if end < start or start < 0:
                        raise ProjectError("damaged", "This project has a clip position Sagit cannot read.")
                    if e.get("producer") in self.media:
                        shots.append({"at": at, "start": start, "length": end - start + 1,
                                      "clip": self.media[e.get("producer")]})
                    at += end - start + 1
            if shots:
                tracks.append(shots)
        if len(tracks) != 1:
            raise ProjectError("unsupported", "Sagit supports one video track of clips for now.")
        self.shots = tracks[0]
        self.length = self.shots[-1]["at"] + self.shots[-1]["length"]

    def stale(self, folder):
        """Bin ids whose source file no longer matches the details Kdenlive stored."""
        return [i for i, c in self.clips.items()
                if (Path(folder) / c["path"]).is_file() and c["hash"] and kdenlive_hash(Path(folder) / c["path"]) != c["hash"]]

    def relink(self, bin_id, new_path, folder):
        """Point every record of one bin clip at another file, and forget its old proxy and details."""
        new_path = safe_path(new_path, None)
        for e in self.root.iter():
            if e.tag in ("chain", "producer") and self.media.get(e.get("id")) == bin_id:
                put(e, "resource", new_path)
                put(e, "kdenlive:clipname", PurePosixPath(new_path).name)
                put(e, "kdenlive:file_hash", kdenlive_hash(Path(folder) / new_path))
                put(e, "kdenlive:file_size", (Path(folder) / new_path).stat().st_size)
                drop(e, lambda n: n in ("kdenlive:proxy", "kdenlive:originalurl") or n.startswith(("kdenlive:original.", "meta.")))
        self.clips[bin_id].update(path=new_path, proxy=None)

    def use_sources(self):
        """Point proxied clips at their source files. For the temporary copy Sagit renders, never the editor's file."""
        for e in self.root.iter():
            clip = self.clips.get(self.media.get(e.get("id"))) if e.tag in ("chain", "producer") else None
            if clip and clip["proxy"]:
                put(e, "resource", clip["path"])
                drop(e, lambda n: n in ("kdenlive:proxy", "kdenlive:originalurl") or n.startswith("kdenlive:original."))

    def write(self, target):
        """Write a new file. Refuses to overwrite anything."""
        with open(target, "xb") as f:
            f.write(b"<?xml version='1.0' encoding='utf-8'?>\n" + ET.tostring(self.root, encoding="utf-8"))
