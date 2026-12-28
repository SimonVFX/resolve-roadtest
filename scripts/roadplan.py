#!/usr/bin/env python3
"""Compile a single continuous drive to exclusive-end frame ranges, without Resolve."""
from __future__ import annotations

import argparse
import json
import sys
from fractions import Fraction
from pathlib import Path

ROUTE = {"drive", "reaction", "sync", "travel"}
AUDIO = {"opening": "host", "closing": "host", "highlight": "sync",
         "logo": "none", "explain": "vo", "sync": "sync",
         "recap": "underlay", "drive": "none", "reaction": "none", "travel": "none"}


def integer(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} 应为不小于 {minimum} 的整数帧")
    return value


def fps_value(value):
    if isinstance(value, bool):
        raise ValueError("帧率无效")
    aliases = {"23.976": "24000/1001", "29.97": "30000/1001",
               "59.94": "60000/1001", "119.88": "120000/1001"}
    fps = Fraction(aliases.get(str(value), str(value)))
    if fps <= 0:
        raise ValueError("帧率应为正数")
    return fps


def check_keys(obj, allowed, label):
    if not isinstance(obj, dict):
        raise ValueError(f"{label} 必须是对象")
    extra = set(obj) - set(allowed)
    if extra:
        raise ValueError(f"{label} 未知字段 {sorted(extra)}")


def compile_plan(data):
    check_keys(data, ["fps", "record_start", "events", "recaps"], "项目")
    fps = fps_value(data["fps"])
    start = cursor = integer(data.get("record_start", 0), "record_start")
    if not isinstance(data["events"], list) or not data["events"]:
        raise ValueError("events 至少要有一行")
    rows, warnings, named = [], [], {}
    last = None
    pending = None

    def add(ev, position, overlay=False):
        check_keys(ev, ("id", "kind", "src", "frames", "label", "vo", "on", "at"), "事件")
        tag, kind = ev["id"], ev["kind"]
        if not isinstance(tag, str) or not tag.strip() or tag in named:
            raise ValueError(f"空白或重复 id {tag}")
        if not isinstance(kind, str) or kind not in AUDIO or (kind == "recap") != overlay:
            raise ValueError(f"{tag} 无效类型或轨道")
        if not overlay and ("on" in ev or "at" in ev):
            raise ValueError(f"{tag} on 和 at 仅供回顾叠画使用")
        if "label" in ev and not isinstance(ev["label"], str):
            raise ValueError(f"{tag} label 应为文本")
        takes = kind in ROUTE or kind in ("recap", "highlight")
        src = ev.get("src")
        if takes != ("src" in ev):
            raise ValueError(f"{tag} 检查 src 是否适用于该类型")
        length = None
        if takes:
            if not isinstance(src, list) or len(src) != 2:
                raise ValueError(f"{tag} src 需要两个整数帧")
            left, right = [integer(x, tag) for x in src]
            length = right - left
            if length <= 0:
                raise ValueError(f"{tag} 源片段应为正时长")
        frames = integer(ev.get("frames", length), tag, 1)
        if kind in ("travel", "recap"):
            if frames >= length:
                raise ValueError(f"{tag} 快进的成片帧数须短于源区间")
        elif takes and length != frames:
            raise ValueError(f"{tag} 同期及关键动作须保持原速，另拆快进段")
        mode = AUDIO[kind]
        vo = None
        if "vo" in ev:
            if kind not in ("drive", "reaction", "travel", "explain"):
                raise ValueError(f"{tag} 配音不能替换同期或主持人原声")
            region = ev["vo"]
            if not isinstance(region, list) or len(region) != 2:
                raise ValueError(f"{tag} vo 需填区间 [相对入点,相对出点]")
            x, y = [integer(f, tag) for f in region]
            if x >= y or y > frames:
                raise ValueError(f"{tag} 配音超出画面或区间无效，延长画面或调整断句")
            vo, mode = [position + x, position + y], "vo"
        elif kind == "explain":
            vo = [position, position + frames]
        if kind == "travel" and frames >= 3 * fps and vo is None:
            warnings.append(f"{tag} 无配音快进超过或达到 3 秒，复核节奏与配乐回升")
        row = dict(id=tag, label=ev.get("label", tag), kind=kind, src=src,
                   start=position, end=position+frames, frames=frames,
                   speed_percent=round(100 * length / frames, 6) if takes else None,
                   audio=mode, vo=vo, source_audio=mode=="sync")
        if overlay:
            row["on"] = ev["on"]
        named[tag] = row
        rows.append(row)
        return row

    for ev in data["events"]:
        r = add(ev, cursor)
        kind, tag = r["kind"], r["id"]
        if pending is not None and kind != "reaction":
            raise ValueError(f"{pending} 讲解后先用 reaction 展示原场景如何通过")
        if kind == "explain":
            if last is None:
                raise ValueError(f"{tag} 需要前一段行车场景作锚点")
            pending = tag
        if kind in ROUTE:
            left, right = r["src"]
            if last is not None and left != last:
                raise ValueError(f"{tag} 主线源区间不连续，期望 {last} 实际 {left}，检查遗漏或闪回")
            last, pending = right, None
        cursor = r["end"]
    if pending is not None:
        raise ValueError(f"{pending} 缺少同场 reaction")
    recaps = data.get("recaps", [])
    if not isinstance(recaps, list):
        raise ValueError("recaps 必须是列表")
    occupied = []
    for ev in recaps:
        if not isinstance(ev, dict) or not isinstance(ev.get("on"), str):
            raise ValueError("每个叠画需要 on")
        parent = named.get(ev["on"])
        if not parent or parent["kind"] != "closing":
            raise ValueError("回顾 on 必须指向 closing")
        r = add(ev, parent["start"] + integer(ev["at"], "at"), True)
        a, b = r["start"], r["end"]
        if b > parent["end"] or any(a < y and b > x for x, y in occupied):
            raise ValueError(f"{r['id']} 回顾越出结尾或与其他回顾重叠")
        occupied.append((a,b))
    return dict(fps=str(fps), start=start, end=cursor, frames=cursor-start,
                seconds=round(float((cursor-start)/fps), 3), rows=rows, warnings=warnings)


def main():
    parser = argparse.ArgumentParser(description="从路测事件表计算剪点、源区间和变速。只写新文件。")
    parser.add_argument("plan", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    try:
        obj = compile_plan(json.loads(args.plan.read_text(encoding="utf-8-sig")))
        out = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as f:
                f.write(out)
            print(f"{len(obj['rows'])} 行，主线 {obj['frames']} 帧，{obj['seconds']} 秒")
            for note in obj["warnings"]:
                print(note, file=sys.stderr)
        else:
            sys.stdout.write(out)
    except (OSError, ValueError, KeyError, ZeroDivisionError, TypeError) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
