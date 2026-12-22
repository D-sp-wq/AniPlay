import errno
import os
from pathlib import Path

import pytest

from app.services import organizer
from app.services.organizer import (
    OrganizeError,
    build_plan,
    episode_number,
    execute_plan,
    move_file,
    remove_empty_dirs,
    sanitize_name,
)


def touch(path: Path, content: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def names(paths) -> list[str]:
    return sorted(p.name for p in paths)


def test_sanitize_name_removes_characters_not_allowed_on_windows_or_smb():
    assert sanitize_name('Re:Zero? / "Season" <2>') == "Re Zero Season 2"
    assert sanitize_name("末尾有点...") == "末尾有点"
    assert sanitize_name("///") == "未命名"
    assert len(sanitize_name("长" * 500)) <= 120


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("05", 5), ("5", 5), ("05v2", 5), ("123", 123), ("12.5", None), ("", None), (None, None), ("OVA", None)],
)
def test_episode_number(raw, expected):
    assert episode_number(raw) == expected


def test_episode_is_found_when_name_ends_right_before_extension(tmp_path):
    media = tmp_path / "Anime"
    src = touch(tmp_path / "dl" / "Show Name - 07.mkv")

    assert build_plan(src, media, "Show Name", 1).moves[0].dst.name == "Show Name - S01E07.mkv"


def test_single_file_is_renamed_for_jellyfin(tmp_path):
    media = tmp_path / "Anime"
    src = touch(tmp_path / "dl" / "[LoliHouse] 某番 - 05 [1080p].mkv")

    plan = build_plan(src, media, "某番", 1, task_episode="05")

    assert len(plan.moves) == 1
    assert plan.moves[0].dst == media / "某番" / "Season 01" / "某番 - S01E05.mkv"
    assert plan.skipped == []

    execute_plan(plan)
    assert not src.exists()
    assert plan.moves[0].dst.read_bytes() == b"x"


def test_episode_falls_back_to_file_name_when_task_has_none(tmp_path):
    media = tmp_path / "Anime"
    src = touch(tmp_path / "dl" / "[Group] Show - 12 [1080p].mp4")

    plan = build_plan(src, media, "Show", 2)

    assert plan.moves[0].dst.name == "Show - S02E12.mp4"
    assert plan.moves[0].dst.parent.name == "Season 02"


def test_collection_folder_with_subtitles_and_junk(tmp_path):
    media = tmp_path / "Anime"
    folder = tmp_path / "dl" / "[Group] Show [01-03]"
    touch(folder / "[Group] Show - 01 [1080p].mkv")
    touch(folder / "[Group] Show - 02 [1080p].mkv")
    touch(folder / "[Group] Show - 03 [1080p].mkv")
    touch(folder / "[Group] Show - 01 [1080p].sc.ass")
    touch(folder / "[Group] Show - 02 [1080p].sc.ass")
    touch(folder / "cover.jpg")
    touch(folder / "info.nfo")
    touch(folder / "NCOP" / "[Group] Show NCOP [1080p].mkv")

    plan = build_plan(folder, media, "Show", 1)

    dsts = sorted(m.dst.name for m in plan.moves)
    assert dsts == [
        "Show - S01E01.mkv",
        "Show - S01E01.sc.ass",
        "Show - S01E02.mkv",
        "Show - S01E02.sc.ass",
        "Show - S01E03.mkv",
    ]
    # 片头片尾无法识别集数：跳过并告诉用户，不影响其他集
    assert any("NCOP" in message and "无法识别集数" in message for message in plan.skipped)
    # 封面和 nfo 不是视频也不是字幕，不处理也不报错
    assert not any("cover" in m.src.name or "nfo" in m.src.name for m in plan.moves)

    execute_plan(plan)
    remove_empty_dirs(folder)
    # 文件夹里还剩没处理的文件，不能被删掉
    assert (folder / "cover.jpg").exists()
    assert (folder / "NCOP" / "[Group] Show NCOP [1080p].mkv").exists()


def test_empty_download_folder_is_removed_after_moving(tmp_path):
    media = tmp_path / "Anime"
    folder = tmp_path / "dl" / "[G] Show - 01"
    touch(folder / "sub" / "[G] Show - 01 [1080p].mkv")

    execute_plan(build_plan(folder, media, "Show", 1))
    remove_empty_dirs(folder)

    assert not folder.exists()
    assert (tmp_path / "dl").exists()  # 只清自己的文件夹，不动上一级下载目录


def test_illegal_characters_in_title_are_cleaned_in_path(tmp_path):
    media = tmp_path / "Anime"
    src = touch(tmp_path / "dl" / "[G] x - 01.mkv")

    plan = build_plan(src, media, "Re:Zero? 第二季", 1, "01")

    assert plan.moves[0].dst == media / "Re Zero 第二季" / "Season 01" / "Re Zero 第二季 - S01E01.mkv"


def test_two_files_for_same_episode_stop_everything(tmp_path):
    media = tmp_path / "Anime"
    folder = tmp_path / "dl" / "pack"
    a = touch(folder / "[G] Show - 01 [1080p].mkv")
    b = touch(folder / "[G] Show - 01 [720p].mkv")

    with pytest.raises(OrganizeError, match="第 1 集"):
        build_plan(folder, media, "Show", 1)

    assert a.exists() and b.exists()
    assert not media.exists()


def test_no_video_files_is_an_error(tmp_path):
    media = tmp_path / "Anime"
    folder = tmp_path / "dl" / "docs"
    touch(folder / "readme.txt")

    with pytest.raises(OrganizeError, match="没有可以整理的视频"):
        build_plan(folder, media, "Show", 1)


def test_single_movie_without_episode_organizes_as_episode_one(tmp_path):
    media = tmp_path / "Anime"
    src1 = touch(tmp_path / "dl1" / "[Prejudice-Studio] 剧场版「BanG Dream! Ave Mujica prima aurora」[Movie][Bilibili 1080P].mp4")
    plan1 = build_plan(src1, media, "BanG Dream! Ave Mujica prima aurora", 1)
    assert len(plan1.moves) == 1
    assert plan1.moves[0].dst.name == "BanG Dream! Ave Mujica prima aurora - S01E01.mp4"

    src2 = touch(tmp_path / "dl2" / "[G] Some Movie [1080p].mkv")
    plan2 = build_plan(src2, media, "Some Movie", 1)
    assert len(plan2.moves) == 1
    assert plan2.moves[0].dst.name == "Some Movie - S01E01.mkv"


def test_multi_part_episodes_organize_in_order(tmp_path):
    media = tmp_path / "Anime"
    folder = tmp_path / "dl"
    touch(folder / "[G] Show 前篇 [1080p].mkv")
    touch(folder / "[G] Show 后篇 [1080p].mkv")
    plan = build_plan(folder, media, "Show", 1)
    assert sorted(m.dst.name for m in plan.moves) == [
        "Show - S01E01.mkv",
        "Show - S01E02.mkv",
    ]

    folder2 = tmp_path / "dl2"
    touch(folder2 / "[G] Show Part 1 [1080p].mkv")
    touch(folder2 / "[G] Show Part 2 [1080p].mkv")
    plan2 = build_plan(folder2, media, "Show", 1)
    assert sorted(m.dst.name for m in plan2.moves) == [
        "Show - S01E01.mkv",
        "Show - S01E02.mkv",
    ]


def test_unknown_episode_extra_video_is_still_an_error(tmp_path):
    media = tmp_path / "Anime"
    src = touch(tmp_path / "dl" / "[G] Show NCOP [1080p].mkv")

    with pytest.raises(OrganizeError, match="无法识别集数"):
        build_plan(src, media, "Show", 1)

    src_plain = touch(tmp_path / "dl2" / "[G] Random Clip [1080p].mkv")
    with pytest.raises(OrganizeError, match="无法识别集数"):
        build_plan(src_plain, media, "Some Show", 1)


def test_missing_source_is_an_error(tmp_path):
    with pytest.raises(OrganizeError, match="找不到下载的文件"):
        build_plan(tmp_path / "nope", tmp_path / "Anime", "Show", 1)


def test_refuses_when_download_location_overlaps_media_library(tmp_path):
    media = tmp_path / "Anime"
    touch(media / "Show" / "Season 01" / "Show - S01E01.mkv")

    with pytest.raises(OrganizeError, match="已经在媒体库"):
        build_plan(media / "Show", media, "Show", 1)
    with pytest.raises(OrganizeError, match="重叠"):
        build_plan(tmp_path, media, "Show", 1)  # 把整个上级目录当成下载内容


def test_existing_destination_is_never_overwritten(tmp_path):
    media = tmp_path / "Anime"
    src = touch(tmp_path / "dl" / "[G] Show - 01.mkv", b"newer-version")
    dst = touch(media / "Show" / "Season 01" / "Show - S01E01.mkv", b"old")

    # 媒体库里已有不同的同名文件：计划阶段就发现并停下（此时种子还没删），谁都不会被覆盖
    with pytest.raises(OrganizeError, match="已有同名"):
        execute_plan(build_plan(src, media, "Show", 1))

    assert dst.read_bytes() == b"old"
    assert src.read_bytes() == b"newer-version"


def test_move_is_idempotent_when_already_moved(tmp_path):
    src = tmp_path / "gone.mkv"
    dst = touch(tmp_path / "out" / "there.mkv")

    assert move_file(src, dst) is False  # 上次已经移动过，这次不当成错误

    with pytest.raises(OrganizeError, match="源文件不见了"):
        move_file(tmp_path / "gone2.mkv", tmp_path / "out" / "missing.mkv")


def _force_cross_device(monkeypatch):
    real_replace = os.replace

    def fake_replace(src, dst):
        if not str(dst).endswith(organizer._PART_SUFFIX) and not str(src).endswith(organizer._PART_SUFFIX):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_replace(src, dst)

    monkeypatch.setattr(organizer.os, "replace", fake_replace)


def test_cross_filesystem_move_copies_verifies_then_deletes(tmp_path, monkeypatch):
    _force_cross_device(monkeypatch)
    src = touch(tmp_path / "dl" / "a.mkv", b"video-bytes")
    dst = tmp_path / "Anime" / "Show" / "Season 01" / "Show - S01E01.mkv"

    assert move_file(src, dst) is True

    assert dst.read_bytes() == b"video-bytes"
    assert not src.exists()
    assert not list(dst.parent.glob("*.aniplay-part"))


def test_cross_filesystem_copy_with_wrong_size_keeps_original(tmp_path, monkeypatch):
    _force_cross_device(monkeypatch)

    def bad_copy(src, dst):
        Path(dst).write_bytes(b"trunc")

    monkeypatch.setattr(organizer.shutil, "copy2", bad_copy)
    src = touch(tmp_path / "dl" / "a.mkv", b"video-bytes")
    dst = tmp_path / "Anime" / "Show" / "Season 01" / "Show - S01E01.mkv"

    with pytest.raises(OrganizeError, match="大小对不上"):
        move_file(src, dst)

    assert src.read_bytes() == b"video-bytes"  # 原文件还在
    assert not dst.exists()
    assert not list(dst.parent.glob("*.aniplay-part"))  # 临时文件已清理


# ---- 重命名模板（C5） ----


def test_custom_template_changes_file_name(tmp_path):
    src = tmp_path / "dl" / "[G] Show - 07.mkv"
    src.parent.mkdir()
    src.write_bytes(b"x")
    plan = build_plan(src, tmp_path / "media", "Show", 2, name_template="{title} S{season}E{episode}")
    assert plan.moves[0].dst.name == "Show S02E07.mkv"


def test_template_validation():
    from app.services.organizer import render_name, validate_name_template

    assert validate_name_template(" {title} - S{season}E{episode} ") == "{title} - S{season}E{episode}"
    for bad in ["{title}", "{title} {episode}", "{title} {season}{episode}{foo}", "{title/x} {season}{episode}", "{season}{episode", "a/{season}{episode}"]:
        try:
            validate_name_template(bad)
        except ValueError:
            continue
        raise AssertionError(f"should reject {bad!r}")
    # 存进库里的坏模板不会让整理失败，退回默认命名
    assert render_name("garbage", "Show", 1, 5) == "Show - S01E05"


def test_conflicting_episode_is_skipped_but_the_rest_of_the_batch_still_moves(tmp_path):
    media = tmp_path / "Anime"
    folder = tmp_path / "dl" / "Batch"
    touch(folder / "[G] Show - 01.mkv", b"one")
    touch(folder / "[G] Show - 02.mkv", b"two")
    touch(media / "Show" / "Season 01" / "Show - S01E01.mkv", b"a-different-file")

    plan = build_plan(folder, media, "Show", 1)
    assert [m.dst.name for m in plan.moves] == ["Show - S01E02.mkv"]
    assert any("S01E01" in note and "同名" in note for note in plan.skipped)


def test_identical_existing_file_is_cleaned_up_not_treated_as_a_conflict(tmp_path):
    """上次复制完了、删原文件前被打断：重试时目标是完整的，补删原文件即可。"""
    media = tmp_path / "Anime"
    src = touch(tmp_path / "dl" / "[G] Show - 01.mkv", b"same-bytes")
    dst = touch(media / "Show" / "Season 01" / "Show - S01E01.mkv", b"same-bytes")
    assert execute_plan(build_plan(src, media, "Show", 1)) == [dst]
    assert not src.exists() and dst.read_bytes() == b"same-bytes"


def test_plan_roundtrips_through_json_and_replays_after_a_crash(tmp_path):
    from app.services.organizer import Plan

    media = tmp_path / "Anime"
    src = touch(tmp_path / "dl" / "[G] Show - 03.mkv", b"x")
    plan = build_plan(src, media, "Show", 1)
    restored = Plan.from_json(plan.to_json())
    assert restored == plan
    execute_plan(restored)
    execute_plan(restored)  # 重复执行是安全的
    assert (media / "Show" / "Season 01" / "Show - S01E03.mkv").exists()


def test_only_files_keeps_other_downloads_in_the_same_folder_untouched(tmp_path):
    """没有顶层文件夹的多文件种子：source 是整个下载目录，只能整理下载器列出的文件。"""
    dl = tmp_path / "dl"
    media = tmp_path / "Anime"
    mine = touch(dl / "[G] Show - 01.mkv", b"mine")
    other = touch(dl / "[H] Other - 07.mkv", b"others")
    with pytest.raises(OrganizeError, match="直接放在下载目录"):
        build_plan(dl, media, "Show", 1, download_dir=dl)
    plan = build_plan(dl, media, "Show", 1, only_files=[mine], download_dir=dl)
    execute_plan(plan)
    assert other.exists() and not mine.exists()


def test_equal_size_different_bytes_survive(tmp_path):
    src = touch(tmp_path / "X - 01.mkv", b"NEW")
    dst = touch(tmp_path / "media/X/Season 01/X - S01E01.mkv", b"OLD")
    for _ in range(2):
        with pytest.raises(OrganizeError):
            build_plan(src, tmp_path / "media", "X", 1)
        with pytest.raises(OrganizeError):
            move_file(src, dst)
    assert (src.read_bytes(), dst.read_bytes()) == (b"NEW", b"OLD")


def test_replay_refuses_replaced_source_or_destination(tmp_path):
    src = touch(tmp_path / "X - 01.mkv", b"AAA")
    plan = organizer.Plan.from_json(build_plan(src, tmp_path / "media", "X", 1).to_json())
    src.write_bytes(b"BBB")
    with pytest.raises(OrganizeError):
        execute_plan(plan)
    assert src.read_bytes() == b"BBB"
    src.unlink()
    dst = touch(plan.moves[0].dst, b"CCC")
    with pytest.raises(OrganizeError):
        execute_plan(plan)
    assert dst.read_bytes() == b"CCC"


def test_subtitle_stem_boundary(tmp_path):
    files = [touch(tmp_path / name) for name in ("X - 1.mkv","X - 10.mkv","X - 11.mkv","X - 10.zh.ass","X - 11.en.srt")]
    for order in (files, files[::-1]):
        plan = build_plan(tmp_path, tmp_path.parent / "media", "X", 1, only_files=order)
        assert {m.dst.name for m in plan.moves if m.kind=="subtitle"} == {
            "X - S01E10.zh.ass", "X - S01E11.en.srt"}


@pytest.mark.parametrize("title", ["A"*120, "很长的番名"*50, "あ"*120])
def test_long_name_keeps_episode_numbers(tmp_path, title):
    folder = tmp_path / "dl"
    for n in ("01","02"):
        touch(folder / f"X - {n}.mkv")
        touch(folder / f"X - {n}.zh.ass")
    done = execute_plan(build_plan(folder, tmp_path / "media", title, 1))
    assert len(set(done)) == 4
    assert all(len(x.name.encode()) <= 255 and "S01E0" in x.name for x in done)


def test_cross_device_same_size_corruption_keeps_original(tmp_path, monkeypatch):
    _force_cross_device(monkeypatch)
    src = touch(tmp_path / "original.mkv", b"aaa")
    dst = tmp_path / "out" / "video.mkv"
    existing = touch(dst.with_name(dst.name + organizer._PART_SUFFIX), b"previous")
    monkeypatch.setattr(organizer.shutil, "copy2", lambda src, part: Path(part).write_bytes(b"bbb"))
    with pytest.raises(OrganizeError):
        move_file(src, dst)
    assert src.read_bytes() == b"aaa" and not dst.exists()
    assert existing.read_bytes() == b"previous"
