#!/usr/bin/env python3
"""Inspect the current Resolve timeline without editing it. Compare two snapshots offline."""
import argparse
import hashlib
import importlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

KINDS = (("video", "V"), ("audio", "A"), ("subtitle", "ST"))
TRACK_KEY = re.compile(r"(?:V|A|ST)[1-9][0-9]*")


def connect(modules=None):
    """Return the current local Resolve handle, without launching or switching projects."""
    common = Path("Blackmagic Design") / "DaVinci Resolve"
    if sys.platform == "darwin":
        roots = [Path("/Library/Application Support") / common / "Developer/Scripting"]
    elif sys.platform == "win32":
        roots = [Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / common /
                 "Support/Developer/Scripting"]
    else:
        roots = [Path("/opt/resolve/Developer/Scripting"), Path("/home/resolve/Developer/Scripting")]
    if os.environ.get("RESOLVE_SCRIPT_API"):
        roots.insert(0, Path(os.environ["RESOLVE_SCRIPT_API"]).expanduser())
    if modules:
        roots = [Path(modules).expanduser()]
    locations = (d for root in roots for d in (root / "Modules", root))
    found = next((d for d in locations if (d / "DaVinciResolveScript.py").is_file()), None)
    if modules and not found:
        raise ValueError("--modules 目录中未找到官方 DaVinciResolveScript.py")
    if found:
        sys.path.insert(0, str(found))
    try:
        api = importlib.import_module("DaVinciResolveScript")
        resolve = api.scriptapp("Resolve")
    except (ImportError, OSError, AttributeError) as exc:
        raise RuntimeError("无法载入官方脚本模块，请检查 --modules 和 RESOLVE_SCRIPT_LIB") from exc
    finally:
        if found:
            sys.path.pop(0)
    if not resolve:
        raise RuntimeError("未连接 Resolve，请检查应用、项目和本地脚本访问配置")
    return resolve


def optional(obj, name, *args):
    method = getattr(obj, name, None)
    return method(*args) if callable(method) else None


def label(value):
    """Remove path-like labels while still detecting changes to the underlying text."""
    if isinstance(value, str) and re.search(r"(?i)file:/{2}|[a-z]:[\\/]|\\\\|(?:^|\s)/\S", value):
        return "[path hidden] " + hashlib.sha256(value.encode()).hexdigest()[:16]
    return value


def identity(obj):
    return {"name": label(obj.GetName()), "id": optional(obj, "GetUniqueId")}


def bounds(obj):
    return {"start": obj.GetStartFrame(), "end": obj.GetEndFrame()}


def clip_info(item):
    media = optional(item, "GetMediaPoolItem")
    props = optional(item, "GetProperties") or {}
    speed = optional(item, "GetSpeed") or {}
    return {
        **identity(item), "type": optional(item, "GetType"),
        "start": item.GetStart(), "end": item.GetEnd(),
        "media_id": optional(media, "GetUniqueId"),
        "source_start": optional(item, "GetSourceStartFrame"),
        "source_end": optional(item, "GetSourceEndFrame"),
        "source_start_sec": optional(item, "GetSourceStartTime"),
        "source_end_sec": optional(item, "GetSourceEndTime"),
        "speed": speed.get("Percentage"), "enabled": optional(item, "GetClipEnabled"),
        "volume": props.get("AudioVolume"), "fades": optional(item, "GetFades"),
        "transform": {k: props[k] for k in ("Pan", "Tilt", "ZoomX", "ZoomY", "RotationAngle",
                      "Opacity", "CropLeft", "CropRight", "CropTop", "CropBottom") if k in props},
    }


def markers(timeline):
    result = {}
    for frame, data in (timeline.GetMarkers() or {}).items():
        row = {key: label(data.get(key)) for key in ("name", "note", "duration", "color")}
        if data.get("customData"):
            row["custom_digest"] = hashlib.sha256(str(data["customData"]).encode()).hexdigest()
        result[str(frame)] = row
    return result


def snapshot(resolve):
    manager = resolve.GetProjectManager()
    project = manager.GetCurrentProject()
    if not project or not project.GetCurrentTimeline():
        raise RuntimeError("请先打开目标工程和时间线")
    tl = project.GetCurrentTimeline()
    def setting(key):
        return tl.GetSetting(key) or project.GetSetting(key)
    info = {
        **identity(tl), **bounds(tl), "start_timecode": tl.GetStartTimecode(),
        "fps": str(setting("timelineFrameRate") or ""),
        "width": setting("timelineResolutionWidth"), "height": setting("timelineResolutionHeight"),
    }
    result = {"schema": 1, "project": identity(project), "timeline": info, "tracks": {},
              "markers": markers(tl)}
    for kind, prefix in KINDS:
        for index in range(1, tl.GetTrackCount(kind) + 1):
            clips = tl.GetItemListInTrack(kind, index)
            if clips is None:
                raise RuntimeError(f"无法读取 {prefix}{index} 的片段列表")
            result["tracks"][f"{prefix}{index}"] = {
                "name": label(tl.GetTrackName(kind, index)),
                "locked": optional(tl, "GetIsTrackLocked", kind, index),
                "enabled": optional(tl, "GetIsTrackEnabled", kind, index),
                "items": [clip_info(c) for c in clips],
            }
    active = manager.GetCurrentProject()
    if (not active or identity(active) != result["project"] or not active.GetCurrentTimeline()
            or identity(active.GetCurrentTimeline()) != identity(tl)
            or bounds(tl) != {"start": info["start"], "end": info["end"]}):
        raise RuntimeError("读取时项目、时间线或长度改变，请在编辑暂停后重新拍快照")
    validate(result)
    return result


def validate(data):
    if data.get("schema") != 1:
        raise ValueError("不支持的快照格式")
    tl = data["timeline"]
    if not tl["fps"] or tl["start"] > tl["end"] or not isinstance(data["markers"], dict):
        raise ValueError("快照中的帧率、时间范围或标记不可用")
    for key, track in data["tracks"].items():
        if not TRACK_KEY.fullmatch(key):
            raise ValueError(f"轨道编号异常 {key}")
        for clip in track["items"]:
            if not tl["start"] <= clip["start"] < clip["end"] <= tl["end"]:
                raise ValueError(f"{key} 存在时间无效或超出时间线的片段，起点 {clip['start']}")


def difference(left, right):
    # Compare items as a multiset so that identical clips and tracks without IDs still work.
    def key(item):
        return json.dumps(item, ensure_ascii=False, sort_keys=True, allow_nan=False)
    old, new = Counter(map(key, left)), Counter(map(key, right))
    return [json.loads(k) for k in (old - new).elements()], [json.loads(k) for k in (new - old).elements()]


def compare(before, after, allow=None, within=None, delta=0, keep_markers=False):
    """Return changes and policy violations. Windows use absolute [start, end) frames."""
    validate(before)
    validate(after)
    issues = []
    a, b = before["timeline"], after["timeline"]
    for key in ("project", "timeline"):
        uid = before[key]["id"]
        if not uid or uid != after[key]["id"]:
            issues.append(f"{key} ID 缺失或不同")
    for key in ("start", "start_timecode", "fps", "width", "height"):
        if a[key] != b[key]:
            issues.append(f"时间线 {key} 改变")
    change = (b["end"] - b["start"]) - (a["end"] - a["start"])
    if change != delta:
        issues.append(f"时长变化 {change} 帧，预期 {delta} 帧")
    tracks = {}
    for code in sorted(set(before["tracks"]) | set(after["tracks"])):
        lt, rt = (x["tracks"].get(code, {}) for x in (before, after))
        old, new = difference(lt.get("items", []), rt.get("items", []))
        props = [k for k in ("name", "locked", "enabled") if lt.get(k) != rt.get(k)]
        if lt == rt:
            continue
        if allow is not None and code not in allow:
            issues.append(f"{code} 不在允许修改的轨道中")
        touched = old + new
        if within and any(c["start"] < within[0] or c["end"] > within[1] for c in touched):
            issues.append(f"{code} 变更涉及指定范围外的片段")
        tracks[code] = {"before_only": len(old), "after_only": len(new), "properties": props,
                        "status": "added" if not lt else "removed" if not rt else "changed",
                        "extent": [min(c["start"] for c in touched), max(c["end"] for c in touched)]
                        if touched else None}
    lm, rm = before["markers"], after["markers"]
    moved = sorted((k for k in set(lm) | set(rm) if lm.get(k) != rm.get(k)), key=float)
    if moved and keep_markers:
        issues.append("时间线标记改变")
    if within:
        for m in moved:
            pos = float(m) + a["start"]
            end = pos + max(float(x.get(m, {}).get("duration") or 1) for x in (lm, rm))
            if pos < within[0] or end > within[1]:
                issues.append("标记变更超出指定范围")
                break
    return {"ok": not issues, "delta_frames": change, "tracks": tracks,
            "marker_offsets": moved, "issues": issues}


def main(argv=None):
    p = argparse.ArgumentParser(description="本地只读时间线检查")
    subs = p.add_subparsers(dest="action", required=True)
    snap = subs.add_parser("snapshot", help="读取当前时间线，保存私用 JSON 或打印到标准输出")
    snap.add_argument("--modules", help="官方 Scripting 或 Modules 目录")
    snap.add_argument("-o", "--output", type=Path, help="指定一个不存在的文件")
    diff = subs.add_parser("diff", help="离线比较两个 JSON，默认检查总长不变")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    diff.add_argument("--allow", help="只允许指定轨道改变，例如 V6,V7")
    diff.add_argument("--within", help="变更前后片段完整范围均须在指定绝对帧内，例如 625:825")
    diff.add_argument("--delta", type=int, default=0, help="预期总时长有符号增量帧")
    diff.add_argument("--keep-markers", action="store_true", help="要求时间线标记不变")
    args = p.parse_args(argv)
    try:
        if args.action == "snapshot":
            result = snapshot(connect(args.modules))
            if args.output:
                text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
                with args.output.open("x", encoding="utf-8") as f:
                    f.write(text + "\n")
                result = {"timeline": result["timeline"],
                          "counts": {k: len(t["items"]) for k, t in result["tracks"].items()}}
        else:
            allow = None if args.allow is None else {t.strip().upper() for t in args.allow.split(",")}
            if allow and not all(TRACK_KEY.fullmatch(t) for t in allow):
                p.error("--allow 需要逗号分隔的轨道编号")
            window = None
            if args.within is not None:
                start, end = map(int, args.within.split(":"))
                if end <= start:
                    p.error("--within 终点必须大于起点")
                window = start, end
            result = compare(json.loads(args.before.read_text(encoding="utf-8-sig")),
                             json.loads(args.after.read_text(encoding="utf-8-sig")),
                             allow, window, args.delta, args.keep_markers)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0 if result.get("ok", True) else 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
        p.exit(2, f"检查未完成，{exc}\n")


if __name__ == "__main__":
    sys.exit(main())
