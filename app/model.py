"""Модель спектакля: треки плейлиста, сохранение и загрузка."""
import json
import os
import re
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path

AUDIO_EXT = {".wav", ".mp3", ".flac", ".ogg", ".aif", ".aiff", ".m4a"}
_NUM = re.compile(r"^\s*(\d+)[\s._\-–—)]*")


def parse_name(path: str):
    """'02 Увертюра.wav' -> (2, 'Увертюра')."""
    stem = Path(path).stem
    m = _NUM.match(stem)
    num = int(m.group(1)) if m else None
    name = _NUM.sub("", stem).strip() or stem
    return num, name


def sort_key(path: str):
    num, name = parse_name(path)
    return (num if num is not None else 10 ** 9, name.lower())


def sorted_audio_files(paths):
    """Раскрывает папки, оставляет аудио и сортирует по номеру в начале названия."""
    files = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            found = [x for x in p.iterdir() if x.is_file() and x.suffix.lower() in AUDIO_EXT]
            if not found:   # в самой папке треков нет — ищем во вложенных (кроме «_версии»)
                found = [x for x in p.rglob("*") if x.is_file() and x.suffix.lower() in AUDIO_EXT
                         and "_версии" not in x.parts]
            files += [str(x) for x in found]
        elif p.suffix.lower() in AUDIO_EXT:
            files.append(str(p))
    return sorted(files, key=sort_key)


@dataclass
class TrackItem:
    path: str
    name: str = ""
    num: int = None
    uid: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    dur: float = 0.0
    in_s: float = 0.0
    out_s: float = 0.0
    note: str = ""
    chain_to: str = None          # uid трека, который запустится после этого
    chain_delay: float = 2.0
    norm_gain: float = 1.0        # множитель выравнивания громкости
    analyzed: bool = False
    ver: int = 1
    user_in_out: bool = False     # IN/OUT выставлены вручную
    post: str = None              # закреплён за постом: 'A' (1-й) или 'B' (2-й)
    fade_in: float = 0.0          # плавное нарастание при старте, с
    level_db: float = 0.0         # уровень трека, дБ (поверх выравнивания)
    loop: bool = False            # зациклить IN–OUT (фон), уводится клавишей F
    fade_others: bool = False     # при запуске плавно увести другой пост
    color: str = None             # цветная метка строки (сцена, акт)
    marks: list = field(default_factory=list)   # метки в треке: {"t": сек, "text": str, "pause": bool}
    scene: int = 0                # сцена пульта SQ7, которая вызывается при запуске (0 — нет)

    @classmethod
    def from_path(cls, path):
        num, name = parse_name(path)
        return cls(path=str(path), name=name, num=num)

    @property
    def length(self):
        return max(0.0, self.out_s - self.in_s)


PADS = 12


class Playlist:
    def __init__(self, name="Плейлист", tracks=None):
        self.name = name
        self.tracks: list[TrackItem] = tracks or []
        self.cursor = 0


class Show:
    """Спектакль = несколько плейлистов (как вкладки в AIMP)."""

    def __init__(self):
        self.playlists: list[Playlist] = [Playlist("Плейлист 1")]
        self.current = 0
        self.path = ""
        self.pads = [None] * PADS        # сэмплер: {"path", "name", "gain_db"}
        self.notes = ""                  # заметки к спектаклю

    @property
    def pl(self) -> Playlist:
        return self.playlists[self.current]

    @property
    def tracks(self):
        return self.pl.tracks

    @tracks.setter
    def tracks(self, value):
        self.pl.tracks = value

    def all_tracks(self):
        for p in self.playlists:
            yield from p.tracks

    def by_uid(self, uid):
        for t in self.all_tracks():
            if t.uid == uid:
                return t
        return None

    def index_of(self, uid):
        for i, t in enumerate(self.tracks):
            if t.uid == uid:
                return i
        return -1

    def playlist_of(self, uid):
        for k, p in enumerate(self.playlists):
            if any(t.uid == uid for t in p.tracks):
                return k
        return -1

    def add_files(self, paths, replace=False):
        items = [TrackItem.from_path(p) for p in sorted_audio_files(paths)]
        if replace:
            self.tracks = items
        else:
            self.tracks += items
        return items

    def new_playlist(self, name, paths):
        """Новый плейлист из папки. Пустой единственный плейлист просто заменяется."""
        items = [TrackItem.from_path(p) for p in sorted_audio_files(paths)]
        if len(self.playlists) == 1 and not self.playlists[0].tracks:
            self.playlists[0] = Playlist(name, items)
            self.current = 0
        else:
            self.playlists.append(Playlist(name, items))
            self.current = len(self.playlists) - 1
        return items

    # ---------- сохранение
    def _tracks_json(self, tracks, base_dir):
        out = []
        for t in tracks:
            d = asdict(t)
            if base_dir:
                try:
                    d["path"] = os.path.relpath(t.path, base_dir)
                except ValueError:
                    pass
            out.append(d)
        return out

    def to_json(self, base_dir=None):
        pads = []
        for pd in self.pads:
            if pd and base_dir:
                try:
                    pd = {**pd, "path": os.path.relpath(pd["path"], base_dir)}
                except ValueError:
                    pass
            pads.append(pd)
        return {"format": "sq7show", "version": 2, "current": self.current, "pads": pads, "notes": self.notes,
                "playlists": [{"name": p.name, "cursor": p.cursor, "tracks": self._tracks_json(p.tracks, base_dir)}
                              for p in self.playlists]}

    def save(self, path):
        path = Path(path)
        data = self.to_json(path.parent)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        self.path = str(path)

    def load(self, path):
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        known = set(TrackItem.__dataclass_fields__)

        def mk(d):
            d = {k: v for k, v in d.items() if k in known}
            p = Path(d["path"])
            if not p.is_absolute():
                d["path"] = str((path.parent / p).resolve())
            return TrackItem(**d)

        if "playlists" in data:
            self.playlists = []
            for pd in data["playlists"]:
                pl = Playlist(pd.get("name", "Плейлист"), [mk(d) for d in pd.get("tracks", [])])
                pl.cursor = int(pd.get("cursor", 0))
                self.playlists.append(pl)
        else:   # файл версии 1 — один плейлист
            self.playlists = [Playlist("Плейлист 1", [mk(d) for d in data.get("tracks", [])])]
        if not self.playlists:
            self.playlists = [Playlist("Плейлист 1")]
        self.current = min(int(data.get("current", 0)), len(self.playlists) - 1)
        self.notes = data.get("notes", "")
        self.pads = [None] * PADS
        for k, pd in enumerate((data.get("pads") or [])[:PADS]):
            if pd and pd.get("path"):
                pp = Path(pd["path"])
                if not pp.is_absolute():
                    pd["path"] = str((path.parent / pp).resolve())
                self.pads[k] = pd
        self.path = str(path)
