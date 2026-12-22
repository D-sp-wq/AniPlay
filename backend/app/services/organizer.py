"""文件整理：把下载好的视频改名并移动到 Jellyfin 能识别的目录结构。

只处理文件系统，不碰数据库和下载器（便于单独测试）。目标结构：

    <媒体库>/<番名>/Season 01/<番名> - S01E05.mkv
    <媒体库>/<番名>/Season 01/<番名> - S01E05.sc.ass   （同名字幕）

安全原则：
- 先生成完整计划再动手：只要计划有问题（找不到视频、目标冲突），一个文件都不会动。
- 绝不覆盖已存在的文件，也不删除任何有内容的目录。
- 不使用硬链接（proot 里没有真正的硬链接）：同一文件系统用重命名，跨文件系统用
  “先复制、校验内容、再删原文件”。
"""

import errno
import hashlib
import json
import os
import re
import shutil
import string
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.services.parser import parse_title

VIDEO_EXTENSIONS = frozenset({".mkv", ".mp4", ".avi", ".m2ts", ".ts", ".webm", ".mov", ".wmv", ".flv"})
SUBTITLE_EXTENSIONS = frozenset({".ass", ".ssa", ".srt", ".sub", ".vtt", ".sup"})

# Windows 和 SMB 共享都不允许的字符，统一替换掉
_ILLEGAL_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_MAX_NAME_LENGTH = 120
_PART_SUFFIX = ".aniplay-part"


class OrganizeError(Exception):
    """整理失败（message 是可以直接显示给用户的中文说明）。"""


@dataclass(frozen=True)
class PlannedMove:
    src: Path
    dst: Path
    kind: str  # "video" 或 "subtitle"
    digest: str
    episode: int | None = None


def _digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise OrganizeError(f"文件不存在或不是普通文件：{path}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass
class Plan:
    moves: list[PlannedMove] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # 被忽略的文件及原因（给用户看）

    def to_json(self) -> str:
        """存进数据库的“整理清单”：删掉种子之前先记下要做什么，中途崩溃后也能接着做完。"""
        return json.dumps(
            {
                "moves": [{"src": str(m.src), "dst": str(m.dst), "kind": m.kind, "digest": m.digest, "episode": m.episode} for m in self.moves],
                "skipped": self.skipped,
            },
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, text: str) -> "Plan":
        data = json.loads(text)
        return cls(
            moves=[PlannedMove(Path(m["src"]), Path(m["dst"]), m["kind"], m.get("digest", ""), m.get("episode")) for m in data["moves"]],
            skipped=list(data.get("skipped", [])),
        )


def sanitize_name(name: str, fallback: str = "未命名") -> str:
    """把番名变成各平台都能用的文件夹/文件名。"""
    cleaned = _ILLEGAL_CHARS.sub(" ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    cleaned = cleaned[:_MAX_NAME_LENGTH].encode("utf-8")[:220].decode("utf-8", "ignore").rstrip(" .")
    return cleaned or fallback


_MOVIE_HINT_RE = re.compile(r"(?:剧场版|劇場版|\bmovie\b|\bova\b|\boad\b|特别篇|特別篇|映画)", re.IGNORECASE)
_EXTRA_VIDEO_RE = re.compile(
    r"(?:\bNCOP\d*\b|\bNCED\d*\b|\bOP\d*\b|\bED\d*\b|\bPV\d*\b|\bCM\d*\b|\bMenu\b|予告|预告|特典)",
    re.IGNORECASE,
)
_PART_NUM_RE = re.compile(r"\bPart[\s._-]*([1-9])\b", re.IGNORECASE)


def _part_episode_number(text: str | None, *, has_middle: bool = False) -> int | None:
    """识别上下集 / 前后篇 / Part 1-3 等分篇标签，映射成连续集数。"""
    if not text:
        return None
    part_match = _PART_NUM_RE.search(text)
    if part_match:
        return int(part_match.group(1))
    if re.search(r"前[篇編编]|上[集卷]|第[一1][部章]", text):
        return 1
    if re.search(r"中[篇編编]|中[集卷]|第[二2][部章]", text):
        return 2
    if re.search(r"第[三3][部章]", text):
        return 3
    if re.search(r"[后後][篇編编]|下[集卷]", text):
        return 3 if has_middle else 2
    return None


def episode_number(raw: str | None) -> int | None:
    """从 "05" / "05v2" / "5" 这类写法得到整数集数；小数集（如 12.5）和无法识别的返回 None。"""
    if not raw:
        return None
    match = re.fullmatch(r"\s*(\d{1,3})(?:v\d+)?\s*", raw, flags=re.IGNORECASE)
    if not match:
        return None
    number = int(match.group(1))
    return number if number >= 0 else None


def _list_files(source: Path) -> list[Path]:
    if source.is_file():
        return [source]
    return sorted(path for path in source.rglob("*") if path.is_file())


def _same_contents(a: Path, b: Path) -> bool:
    try:
        if a.is_symlink() or b.is_symlink() or a.stat().st_size != b.stat().st_size:
            return False
        with a.open("rb") as left, b.open("rb") as right:
            while block := left.read(1024 * 1024):
                if block != right.read(len(block)):
                    return False
            return not right.read(1)
    except OSError:
        return False


def _check_not_overlapping(source: Path, media_dir: Path) -> None:
    """防止把整个媒体库（或它的上级）当成下载目录整理。"""
    source_resolved = source.resolve()
    media_resolved = media_dir.resolve()
    if source_resolved == media_resolved or source_resolved in media_resolved.parents:
        raise OrganizeError("下载位置和媒体库目录重叠，为避免误操作已停止，请检查设置里的目录")
    if media_resolved in source_resolved.parents:
        raise OrganizeError("这些文件已经在媒体库目录里了，不需要整理")


DEFAULT_NAME_TEMPLATE = "{title} - S{season}E{episode}"
_TEMPLATE_FIELDS = {"title", "season", "episode"}


def validate_name_template(template: str) -> str:
    """检查重命名模板，合格返回去掉首尾空格的模板，否则抛 ValueError（给设置页显示）。

    可用占位符：{title} 番名、{season} 季数（两位，如 01）、{episode} 集数（两位，如 05）。
    Jellyfin 靠文件名里的季和集识别剧集，所以 {season} 和 {episode} 必须都有。
    """
    template = template.strip()
    try:
        fields = list(string.Formatter().parse(template))
        names = {name for _, name, _, _ in fields if name is not None}
    except ValueError as exc:
        raise ValueError(f"模板里的大括号不成对：{exc}") from exc
    if any(spec or conversion for _, _, spec, conversion in fields):
        raise ValueError("不支持格式修饰符，请使用 {title} - S{season}E{episode}，季集号会自动补零")
    unknown = names - _TEMPLATE_FIELDS
    if unknown:
        raise ValueError(f"模板里有不认识的占位符：{{{sorted(unknown)[0]}}}，只能用 {{title}} {{season}} {{episode}}")
    if "season" not in names or "episode" not in names:
        raise ValueError("模板里必须同时包含 {season} 和 {episode}，否则 Jellyfin 认不出第几季第几集")
    if re.search(r"[\\/]", template.replace("{", "").replace("}", "")):
        raise ValueError("模板里不能有 / 或 \\，它只决定文件名，目录结构是固定的")
    return template


def render_name(template: str, title: str, season: int, episode: int) -> str:
    """按模板生成不带扩展名的文件名。模板不合格时退回默认模板，保证整理不会因此失败。"""
    try:
        template = validate_name_template(template)
    except ValueError:
        template = DEFAULT_NAME_TEMPLATE
    # 只缩短标题，给扩展名、语言标签和复制临时后缀留出空间。
    title = sanitize_name(title)
    while True:
        name = template.format(title=title, season=f"{season:02d}", episode=f"{episode:02d}")
        if len(name) <= _MAX_NAME_LENGTH and len(name.encode("utf-8")) <= 210:
            return sanitize_name(name)
        if not title:
            raise OrganizeError("模板固定部分过长，请缩短模板")
        title = title[:-1].rstrip(" .")


def build_plan(
    source: Path,
    media_dir: Path,
    show_title: str,
    season: int,
    task_episode: str | None = None,
    name_template: str = DEFAULT_NAME_TEMPLATE,
    only_files: list[Path] | None = None,
    download_dir: Path | None = None,
) -> Plan:
    """根据下载内容生成整理计划。有任何问题抛 OrganizeError，此时还没有动任何文件。

    only_files：下载器告知的、这个种子确切包含的文件。没有顶层文件夹的多文件种子，
    source 会是整个下载目录，必须靠它才不会把别的下载一起整理走。
    """
    if not source.exists():
        raise OrganizeError(f"找不到下载的文件：{source}")
    _check_not_overlapping(source, media_dir)
    if download_dir is not None and only_files is None:
        dl = download_dir.resolve()
        src = source.resolve()
        if src == dl or src in dl.parents:
            raise OrganizeError("这个种子的文件直接放在下载目录里，无法确定哪些属于它，已停止，请手动处理")

    season = max(1, season)
    title_dir = sanitize_name(show_title)
    season_dir = media_dir / title_dir / f"Season {season:02d}"

    if only_files is not None:
        missing = [f.name for f in only_files if not f.is_file()]
        if missing:
            raise OrganizeError("缺少所选文件，请重新校验：" + "、".join(missing))
    files = only_files if only_files is not None else _list_files(source)
    videos = [f for f in files if f.suffix.lower() in VIDEO_EXTENSIONS]
    subtitles = [f for f in files if f.suffix.lower() in SUBTITLE_EXTENSIONS]

    plan = Plan()
    video_targets: dict[Path, Path] = {}  # 源视频 -> 目标视频，用来给字幕配对
    used_destinations: dict[Path, Path] = {}
    has_middle = any(re.search(r"中[篇編编]|中[集卷]", v.stem) for v in videos)
    is_movie_show = bool(_MOVIE_HINT_RE.search(show_title))

    for video in videos:
        episode = None
        if len(videos) == 1:
            episode = episode_number(task_episode)
            if episode is None:
                episode = _part_episode_number(task_episode, has_middle=has_middle)
        if episode is None:
            # 去掉扩展名再解析：“Show - 05.mkv” 这种名字里集数后面紧跟着扩展名，不去掉识别不出来
            episode = episode_number(parse_title(video.stem).episode)
        if episode is None:
            episode = _part_episode_number(video.stem, has_middle=has_middle)
        if (
            episode is None
            and len(videos) == 1
            and not _EXTRA_VIDEO_RE.search(video.stem)
            and (_MOVIE_HINT_RE.search(video.stem) or is_movie_show)
        ):
            # 剧场版 / 单部 OVA 没有集数，按 S01E01 整理进媒体库
            episode = 1
        if episode is None:
            plan.skipped.append(f"{video.name}：无法识别集数，已跳过")
            continue

        file_stem = render_name(name_template, title_dir, season, episode)
        dst = season_dir / f"{file_stem}{video.suffix.lower()}"
        if dst.exists() and not _same_contents(video, dst):
            plan.skipped.append(f"{video.name}：媒体库里已有同名的另一个文件（{dst.name}），已跳过，原文件保留在下载目录")
            continue
        if dst in used_destinations:
            raise OrganizeError(
                f"有两个文件都是第 {episode} 集（{used_destinations[dst].name} 和 {video.name}），"
                "无法决定用哪个，请手动处理"
            )
        used_destinations[dst] = video
        video_targets[video] = dst
        plan.moves.append(PlannedMove(video, dst, "video", _digest(video), episode))

    if not video_targets:
        detail = "；".join(plan.skipped) if plan.skipped else "里面没有视频文件"
        raise OrganizeError(f"没有可以整理的视频：{detail}")

    for sub in subtitles:
        match = _match_subtitle(sub, video_targets)
        if match is None:
            plan.skipped.append(f"{sub.name}：找不到对应的视频，已跳过")
            continue
        video, dst_video = match
        suffix = sub.name[len(video.stem):] if sub.name.startswith(video.stem) else sub.suffix
        dst = dst_video.with_name(dst_video.stem + suffix.lower())
        if dst in used_destinations:
            plan.skipped.append(f"{sub.name}：目标字幕名重复，已跳过")
            continue
        if dst.exists() and not _same_contents(sub, dst):
            plan.skipped.append(f"{sub.name}：媒体库里已有同名的另一个字幕（{dst.name}），已跳过")
            continue
        used_destinations[dst] = sub
        plan.moves.append(PlannedMove(sub, dst, "subtitle", _digest(sub)))

    return plan


def _match_subtitle(
    sub: Path, video_targets: dict[Path, Path]
) -> tuple[Path, Path] | None:
    """字幕和视频文件名开头一致（如 x.mkv 与 x.sc.ass），或整个下载里只有一个视频时配对。"""
    same_folder = [(v, d) for v, d in video_targets.items() if v.parent == sub.parent]
    for video, dst in sorted(same_folder, key=lambda pair: len(pair[0].stem), reverse=True):
        if sub.name.startswith(video.stem + "."):
            return video, dst
    if len(video_targets) == 1:
        video, dst = next(iter(video_targets.items()))
        if sub.name.startswith(video.stem) and sub.name[len(video.stem):][:1].isdigit():
            return None
        return video, dst
    return None


def move_file(src: Path, dst: Path) -> bool:
    """移动一个文件。返回 True 表示这次真的移动了，False 表示之前已经移动过（可以放心重复执行）。"""
    if not src.exists():
        if dst.exists():
            return False  # 上一次整理时已经移过去了
        raise OrganizeError(f"源文件不见了：{src}")
    if dst.exists():
        if _same_contents(src, dst):
            # 上次复制完成、但还没来得及删原文件就被打断了：目标是完整的，补删原文件即可
            try:
                src.unlink()
            except OSError as exc:
                raise OrganizeError(f"删除已整理的原文件 {src.name} 失败：{exc.strerror or exc}") from exc
            return False
        raise OrganizeError(f"目标位置已有同名文件，没有覆盖：{dst}")

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OrganizeError(f"无法创建目录 {dst.parent}：{exc.strerror or exc}（媒体库目录是否可写、磁盘是否已满？）") from exc
    try:
        os.replace(src, dst)
        return True
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise OrganizeError(f"移动 {src.name} 失败：{exc.strerror or exc}") from exc

    # 跨文件系统：先复制到临时名，校验大小，再改成正式名，最后才删原文件
    part = None
    try:
        with tempfile.NamedTemporaryFile(dir=dst.parent, suffix=_PART_SUFFIX, delete=False) as tmp:
            part = Path(tmp.name)
        shutil.copy2(src, part)
        if part.stat().st_size != src.stat().st_size:
            raise OrganizeError(f"复制 {src.name} 后大小对不上，已保留原文件")
        if not _same_contents(src, part) or dst.exists():
            raise OrganizeError("复制校验失败或目标已存在，已保留原文件")
        os.replace(part, dst)
    except OSError as exc:
        raise OrganizeError(f"复制 {src.name} 失败：{exc.strerror or exc}") from exc
    finally:
        if part is not None:
            part.unlink(missing_ok=True)
    try:
        src.unlink()
    except OSError as exc:
        raise OrganizeError(f"删除已整理的原文件 {src.name} 失败：{exc.strerror or exc}") from exc
    return True


def execute_plan(plan: Plan) -> list[Path]:
    """按计划移动文件，返回已经就位的目标文件。出错时抛 OrganizeError（已移动的不会撤销）。"""
    if not plan.moves:
        raise OrganizeError("整理清单为空，请手动核对")
    done: list[Path] = []
    for move in plan.moves:
        current = move.src if move.src.exists() else move.dst
        if not move.digest or _digest(current) != move.digest:
            raise OrganizeError(f"文件已变更或旧清单缺少校验值，请手动核对：{current}")
        move_file(move.src, move.dst)
        done.append(move.dst)
    return done


def remove_empty_dirs(source: Path, protect: Path | None = None) -> None:
    """整理完后清掉空的下载文件夹。只删空目录，里面还有别的文件（如 nfo、封面）就保留。

    protect：不能动的目录（下载根目录），哪怕它现在是空的也不删。"""
    if not source.is_dir():
        return
    if protect is not None and source.resolve() == protect.resolve():
        return
    for current, _dirs, _files in os.walk(source, topdown=False):
        if protect is not None and Path(current).resolve() == protect.resolve():
            continue
        try:
            Path(current).rmdir()
        except OSError:
            pass  # 不为空，保留
