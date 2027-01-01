"""Folio v1 storage shared with the Windows application. Python 3.10+."""
import datetime as dt
import json
import os
from pathlib import Path
import re
from contextlib import contextmanager

MB = 1 << 20
SKILL = re.compile(r"[0-9a-fA-F]{32}\.md")
FIELDS = "Text Title Kind Project Note Source Link Anchor".split()
URL = re.compile(
    r"codex://threads/[a-z0-9_-]{4,160}/?"
    r"|https://chatgpt\.com/(?:(?:g/[a-z0-9_-]+/)?c/[a-z0-9_-]{4,160}/?(?:#[a-z0-9_=-]{1,150})?"
    r"|(?:codex/tasks|dots?/[a-z0-9_-]+/(?:chats?|threads?))/[a-z0-9_-]{4,160}/?)",
    re.I | re.ASCII)


def safe_link(value):
    s = value.strip() if isinstance(value, str) else ""
    return s.rstrip("/") if len(s) <= 2048 and URL.fullmatch(s) else ""


def require(test, message="收藏数据格式错误"):
    if not test:
        raise ValueError(message)


def stamp():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f0Z")


def checked(raw):
    require(isinstance(raw, dict))
    key = raw.get("Id")
    require(isinstance(key, str) and re.fullmatch(r"[a-fA-F0-9]{32}", key))
    c = {"Id": key.lower()}
    for field in FIELDS:
        value = raw.get(field, "收藏" if field == "Kind" else "")
        require(isinstance(value, str) and "\0" not in value and len(value.encode("utf-16-le")) <= 2*MB)
        c[field] = value
    require(c["Text"].strip(), "收藏原文不能为空")
    require(c["Kind"] in {"收藏", "稍后读", "灵感"}, "不支持的标记类别")
    c["Link"] = safe_link(c["Link"])
    for field in ("Created", "Updated"):
        value = raw.get(field)
        require(isinstance(value, str) and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{7}Z", value))
        dt.datetime.strptime(value[:-2], "%Y-%m-%dT%H:%M:%S.%f")
        c[field] = value
    c["Read"] = raw.get("Read", False)
    require(type(c["Read"]) is bool)
    return c


def decode(data):
    require(len(data) <= 32*MB)
    obj = json.loads(data.decode("utf-8-sig"))
    require(isinstance(obj, dict) and obj.get("Format") == "Folio"
            and obj.get("Version") == 1 and isinstance(obj.get("Clips"), list)
            and len(obj["Clips"]) <= 50000, "不支持的备份格式或版本")
    rows = [checked(c) for c in obj["Clips"]]
    require(len({c["Id"] for c in rows}) == len(rows), "收藏编号重复")
    return sorted(rows, key=lambda c: (c["Created"], c["Updated"]), reverse=True)


def encode(rows):
    data = json.dumps({"Format": "Folio", "Version": 1, "Clips": rows},
                      ensure_ascii=False, separators=(",", ":")).encode()
    require(len(rows) <= 50000 and len(data) <= 32*MB, "收藏库超过容量限制")
    return data


@contextmanager
def atomic(path):
    import tempfile
    target = Path(path)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".folio-")
    try:
        with os.fdopen(fd, "wb") as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, target)
    finally:
        Path(tmp).unlink(missing_ok=True)


def skill_text(buf):
    require(0 < len(buf) <= MB and b"\0" not in buf, "无效或超长的 Skill 文件")
    buf.decode("utf-8-sig")
    return buf


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.skills = self.root / "Skills"
        self.path = self.root / "clips.json"
        self.clips = []
        if self.path.exists():
            with self.path.open("rb") as f:
                self.clips = decode(f.read(32*MB + 1))

    def _commit(self, rows):
        rows.sort(key=lambda c: (c["Created"], c["Updated"]), reverse=True)
        data = encode(rows)
        with atomic(self.path) as f:
            f.write(data)
        self.clips[:] = rows

    def read_font_size(self):
        """Reading preferences stay on this device, outside of exported clips."""
        try:
            with (self.root / "reader-size.txt").open("rb") as stream:
                points = int(stream.read(16))
            return points if 10 <= points <= 28 else 13
        except (OSError, ValueError):
            return 13

    def set_font_size(self, points):
        require(isinstance(points, int) and 10 <= points <= 28, "字号超出范围")
        with atomic(self.root / "reader-size.txt") as stream:
            stream.write(str(points).encode("ascii"))

    def save(self, c):
        import uuid
        old = next((x for x in self.clips if x["Id"] == c.get("Id")), {})
        now = stamp()
        row = checked({**old, **c, "Id": c.get("Id") or uuid.uuid4().hex,
                       "Created": c.get("Created") or old.get("Created") or now, "Updated": now})
        self._commit([x for x in self.clips if x["Id"] != row["Id"]] + [row])
        return row

    def remove(self, id):
        self._commit([c for c in self.clips if c["Id"] != id])

    def _local(self):
        require(not self.skills.is_symlink() and self.skills.resolve().parent == self.root.resolve(),
                "不支持链接目录")
        files = {}
        size = 0
        if self.skills.is_dir():
            for p in self.skills.iterdir():
                if not SKILL.fullmatch(p.name):
                    continue
                require(not p.is_symlink() and p.is_file(), "不支持链接文件")
                with p.open("rb") as f:
                    files[p.name] = skill_text(f.read(MB+1))
                size += len(files[p.name])
                require(len(files) <= 2048 and size <= 64*MB, "Skill 库超过容量限制")
        return files

    def export_zip(self, path):
        import zipfile
        require(Path(path).suffix.lower() == ".zip", "请选择 .zip 文件")
        with atomic(path) as f, zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("clips.json", encode(self.clips))
            for name, buf in self._local().items():
                z.writestr("Skills/" + name, buf)

    def import_zip(self, path):
        import uuid
        import zipfile
        require(Path(path).stat().st_size <= 128*MB, "备份过大")
        incoming, docs, seen, total = None, [], set(), 0
        with zipfile.ZipFile(path) as z:
            require(len(z.filelist) <= 2049, "备份文件过多")
            for info in z.infolist():
                name = info.orig_filename
                require(name.lower() not in seen and name == info.filename, "无效或重复的文件名")
                seen.add(name.lower())
                if name == "clips.json":
                    require(info.file_size <= 32*MB)
                    incoming = decode(z.read(info))
                else:
                    require(name.startswith("Skills/") and SKILL.fullmatch(name[7:]), "未知备份路径")
                    total += info.file_size
                    require(info.file_size <= MB and total <= 64*MB, "Skill 体积超过限制")
                    docs.append(skill_text(z.read(info)))
        require(incoming is not None, "找不到 clips.json，请选择拾页 ZIP 备份")
        rows = self.clips.copy()
        ids = {c["Id"] for c in rows}
        def key(c):
            return tuple(c[k] for k in FIELDS) + (c["Read"],)
        keys = {key(c) for c in rows}
        conflicts = 0
        for c in incoming:
            if key(c) in keys:
                continue
            if c["Id"] in ids:
                conflicts += 1
                c["Id"] = uuid.uuid4().hex
            rows.append(c)
            ids.add(c["Id"])
            keys.add(key(c))
        local = self._local()
        pending = set(docs).difference(local.values())
        require(len(local)+len(pending) <= 2048 and
                sum(map(len, local.values()))+sum(map(len, pending)) <= 64*MB, "合并后 Skill 库超过容量")
        added = len(rows)-len(self.clips)
        created = []
        try:
            if pending:
                self.skills.mkdir(exist_ok=True)
            for data in pending:
                dest = self.skills / (uuid.uuid4().hex + ".md")
                with atomic(dest) as f:
                    f.write(data)
                created.append(dest)
            if added:
                self._commit(rows)
        except Exception:
            for dest in created:
                dest.unlink(missing_ok=True)
            raise
        skipped = len(incoming) + len(docs) - added - len(created)
        return (f"已合并 {added} 条收藏、{len(created)} 份 Skill，跳过 {skipped} 项重复内容。"
                + (f"已保留 {conflicts} 个冲突版本。" if conflicts else ""))

    def export_html(self, path, template):
        require(Path(path).suffix.lower() == ".html", "请保存为 .html")
        require(Path(path).resolve() != Path(template).resolve(), "请勿覆盖阅读器模板")
        html = Path(template).read_text(encoding="utf-8-sig")
        require(html.count("/*CLIPS*/[]") == 1, "阅读器模板格式错误")
        rows = [dict(c, Link=safe_link(c.get("Link"))) for c in self.clips]
        payload = json.dumps(rows, ensure_ascii=True).replace("<", "\\u003c").replace(
            ">", "\\u003e").replace("&", "\\u0026")
        with atomic(path) as f:
            f.write(html.replace("/*CLIPS*/[]", payload).encode())
