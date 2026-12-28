#!/usr/bin/env python3
"""Preflight by default. Append selected silent, same-rate road clips to a free interval."""
import argparse
import json
import math
from pathlib import Path

from roadplan import compile_plan, fps_value
from resolve_probe import connect, snapshot, validate


def check_rows(plan, before, track, picks):
    validate(before)
    timeline = before["timeline"]
    for ref in (before["project"], timeline):
        if not ref.get("id"):
            raise ValueError("缺少项目或时间线唯一标识")
    if fps_value(timeline["fps"]) != fps_value(plan["fps"]):
        raise ValueError("计划和时间线帧率不一致")
    lane = before["tracks"].get("V" + str(track))
    if not lane or lane["locked"] is not False or lane["enabled"] is not True:
        raise ValueError("请使用存在、已启用、未锁定的视频轨")
    selected = sorted((r for r in plan["rows"] if r["id"] in picks),
                      key=lambda x: x["start"])
    if not selected or len(selected) != len(picks):
        raise ValueError("检查 --ids 中的重复或未知 id")
    last = timeline["start"]
    for row in selected:
        a, b = row["start"], row["end"]
        if not row["src"] or row["source_audio"]:
            raise ValueError(f"{row['id']} 不适用静音铺画工具")
        if not timeline["start"] <= a < b <= timeline["end"] or a < last:
            raise ValueError("区间越界或相互重叠。此工具只用于已有时间线内部")
        if any(i["start"] < b and a < i["end"] for i in lane["items"]):
            raise ValueError(f"V{track} 的 [{a}, {b}) 已有片段，停止写入")
        last = b
    return selected


def source(folder, wanted):
    for obj in folder.GetClipList() or []:
        if obj.GetUniqueId() == wanted:
            return obj
    for child in folder.GetSubFolderList() or []:
        result = source(child, wanted)
        if result:
            return result
    return None


def active(resolve, expected):
    project = resolve.GetProjectManager().GetCurrentProject()
    tl = project.GetCurrentTimeline() if project else None
    if (not tl or project.GetUniqueId() != expected["project"]["id"]
            or tl.GetUniqueId() != expected["timeline"]["id"]
            or tl.GetEndFrame() != expected["timeline"]["end"]):
        raise RuntimeError("当前项目、时间线或长度已变化")
    return project, tl


def apply(resolve, before, track, rows, media_id, backup):
    if not media_id or not media_id.strip() or not backup or backup.suffix.lower() != ".drt" or backup.exists():
        raise ValueError("需要源素材 ID 和未占用的 .drt 备份路径")
    project, tl = active(resolve, before)
    pool = project.GetMediaPool()
    media = source(pool.GetRootFolder(), media_id)
    if not media:
        raise ValueError("找不到指定源素材")
    if fps_value(media.GetClipProperty("FPS")) != fps_value(before["timeline"]["fps"]):
        raise ValueError("源帧率不同，先人工确认映射")
    total = int(media.GetClipProperty("Frames"))
    if any(r["src"][1] > total for r in rows):
        raise ValueError("计划超出源时长")
    if snapshot(resolve) != before:
        raise RuntimeError("工程与原快照不同，未写入")
    if not tl.Export(str(backup.resolve()), resolve.EXPORT_DRT) or not backup.is_file() or not backup.stat().st_size:
        raise RuntimeError("未生成有效的本地时间线备份")
    if snapshot(resolve) != before:
        raise RuntimeError("当前工程与核对过的快照不同，请重读差异")
    created = []
    try:
        for r in rows:
            active(resolve, before)
            clips = tl.GetItemListInTrack("video", track)
            if (clips is None or tl.GetIsTrackLocked("video", track)
                    or not tl.GetIsTrackEnabled("video", track)
                    or any(c.GetStart() < r["end"] and r["start"] < c.GetEnd() for c in clips)):
                raise RuntimeError("目标区间已变化")
            x = r["src"][0]
            result = pool.AppendToTimeline([dict(mediaPoolItem=media, mediaType=1,
                       startFrame=x, endFrame=x+r["frames"], recordFrame=r["start"],
                       trackIndex=track)])
            if not result or len(result) != 1:
                raise RuntimeError("达芬奇没有返回唯一画面片段")
            item = result[0]
            created.append((item.GetUniqueId(), r["id"]))
            if item.GetStart() != r["start"] or item.GetEnd() != r["end"]:
                raise RuntimeError("实际插入位置异常")
            speed = r["speed_percent"]
            if speed != 100:
                if not item.SetSpeed({"Percentage": speed, "RippleTimeline": False}):
                    raise RuntimeError("当前接口没有成功变速")
                if not item.SetProperties({"RetimeProcess": resolve.RETIME_NEAREST}):
                    raise RuntimeError("请检查当前版本的重定时选项")
            if (item.GetStart() != r["start"] or item.GetEnd() != r["end"]
                    or abs(item.GetSourceStartFrame()-x) > 1
                    or not math.isclose(item.GetSpeed()["Percentage"], speed, abs_tol=0.03)
                    or item.GetMediaPoolItem().GetUniqueId() != media_id):
                raise RuntimeError("片段回读与计划不一致")
            if not item.SetName(r["label"]):
                raise RuntimeError("未能设置片段名")
        after = snapshot(resolve)
        key = f"V{track}"
        new_ids = {uid for uid, _ in created}
        lane = after["tracks"][key]
        old = [item for item in lane["items"] if item["id"] not in new_ids]
        if len(lane["items"]) - len(old) != len(rows) or None in new_ids:
            raise RuntimeError("实际新增数量或轨道与计划不同")
        lane["items"] = old
        if after != before:
            raise RuntimeError("新增片段之外的内容发生了变化")
    except Exception as exc:
        raise RuntimeError(f"{exc}。停止后续写入，已返回的片段 {created}。先核对现场与备份，勿重复运行。") from exc
    return created


def main():
    parser = argparse.ArgumentParser(description="给已有剪辑铺静音路测画面。默认离线预检，不启动 Resolve。")
    parser.add_argument("plan", type=Path)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--track", type=int, required=True)
    parser.add_argument("--ids", nargs="+", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--modules")
    parser.add_argument("--media-id")
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    try:
        def read(p):
            return json.loads(p.read_text(encoding="utf-8-sig"))
        before = read(args.before)
        rows = check_rows(compile_plan(read(args.plan)), before, args.track, args.ids)
        print(json.dumps({"project": before["project"], "timeline": before["timeline"],
                          "track": args.track, "video_only": True, "clips": rows},
                         ensure_ascii=False, indent=2))
        if args.apply:
            if not args.media_id or not args.backup:
                parser.error("写入需要 --media-id 和 --backup")
            print(apply(connect(args.modules), before, args.track, rows, args.media_id, args.backup))
            print("画面已写入，请在 Resolve 内核对并保存。")
        else:
            print("仅预检目标区间，未连接工程。未验证源素材。")
    except (ValueError, TypeError, KeyError, OSError, AttributeError, RuntimeError, ZeroDivisionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
