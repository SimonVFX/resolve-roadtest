#!/usr/bin/env python3
"""检查、保守清理、按原始帧位顺移 UTF-8 SRT。纯标准库，不连接剪辑软件。"""
import argparse
import re
import sys
import unicodedata
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


TIME = r"[0-9]{2,}:[0-5][0-9]:[0-5][0-9],[0-9]{3}"
RANGE = re.compile(rf"({TIME})[ \t]*-->[ \t]*({TIME})")
FILLER = "额呃啊哦噢哎嗯诶唔呀哇"
# 只自动清理有明确分隔的语气词。粘连的语气词留给听校。
ISOLATED = re.compile(r"(?<!\S)[" + FILLER + r"]+(?!\S)")
CANDIDATE = re.compile(r"[呃啊哦噢哎嗯诶唔呀哇]|(?<!\w)额(?!定|外|度|头|温|角|面|数|满|付)")
SENTENCE = "。！？、；…!?;"
MARKUP = re.compile(r"<[^>]+>|\{[^}]+\}")


@dataclass(frozen=True)
class Cue:
    number: int
    start: int  # 毫秒，含
    end: int    # 毫秒，不含
    text: str


def millis(tc):
    h, m, s, ms = map(int, re.split("[:,]", tc))
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def stamp(ms):
    s, part = divmod(ms, 1000)
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d},{part:03d}"


def nearest(n, d):
    return (2 * n + d) // (2 * d)


def to_ms(frame, fps):
    return nearest(frame * 1000 * fps.denominator, fps.numerator)


def to_frame(ms, fps):
    return nearest(ms * fps.numerator, 1000 * fps.denominator)


def load_srt(path):
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        raise ValueError("字幕为空")
    cues = []
    for num, block in enumerate(re.split(r"\n(?:[ \t]*\n)+", raw), 1):
        lines = block.splitlines()
        if not re.fullmatch(r"[0-9]+", lines[0].strip()) or int(lines[0]) != num:
            raise ValueError(f"第 {num} 块序号错误，序号应从 1 连续递增")
        match = RANGE.fullmatch(lines[1].strip()) if len(lines) > 1 else None
        if not match:
            raise ValueError(f"第 {num} 条时间码格式错误，使用 HH:MM:SS,mmm --> HH:MM:SS,mmm")
        body = "\n".join(lines[2:])
        if not body.strip() or "-->" in body:
            raise ValueError(f"第 {num} 条为空或缺少条目间空行")
        cues.append(Cue(num, millis(match[1]), millis(match[2]), body))
    return cues


def clean_line(text):
    if MARKUP.search(text):
        return text
    original = text
    # 保留数字小数、千分位、英文缩写、负号等有意义的记号，另行报告。
    text = re.sub(r"[" + SENTENCE + "]", " ", text)
    text = re.sub(r"(?<![0-9])[,，]|[,，](?![0-9])", " ", text)
    text = re.sub(r"(?<![0-9A-Za-z])\.(?![0-9A-Za-z])|(?<=[0-9])\.(?![0-9A-Za-z])", " ", text)
    cleaned = " ".join(ISOLATED.sub(" ", text).split())
    return cleaned or original  # 单独语气行不自动删掉其时段


def text_warnings(text):
    if "\n" in text:
        yield "多行字幕，核对断句"
    if MARKUP.search(text):
        yield "含富文本标记，检查样式和正文"
    if CANDIDATE.search(text):
        yield "可能有语气词，请听校"
    no_decimal = re.sub(r"(?<=[0-9])\.(?=[0-9])", "", text)
    marks = sorted({c for c in no_decimal if unicodedata.category(c).startswith("P")})
    if marks:
        yield "待检查标点 " + "".join(marks)


def transform(cues, fps, inserts, clean):
    out, errors, warnings = [], [], []
    last_start, last_end = -1, -1
    for c in cues:
        info = f"第 {c.number} 条 {stamp(c.start)}"
        if c.end <= c.start:
            errors.append(f"{info} 出点必须晚于入点")
        if c.start < last_start:
            errors.append(f"{info} 时间顺序错误")
        if c.start < last_end:
            errors.append(f"{info} 与前面的字幕重叠")
        last_start, last_end = c.start, max(last_end, c.end)
        a, b = to_frame(c.start, fps), to_frame(c.end, fps)
        for label, ms, f in (("入", c.start, a), ("出", c.end, b)):
            if to_ms(f, fps) != ms:
                errors.append(f"{info} {label}点 {stamp(ms)} 不在帧边界上，最近为 {stamp(to_ms(f, fps))}")
        shift = 0
        for at, length in inserts:
            if a < at < b:
                errors.append(f"{info} 跨过插入点 {at}，请先按原声重新断句")
            elif a >= at:
                shift += length
        text = "\n".join(clean_line(line) for line in c.text.splitlines()) if clean else c.text
        if not text.strip() or any(not line.strip() for line in text.splitlines()):
            errors.append(f"{info} 清理后有空行，请人工核对")
        for issue in text_warnings(text):
            warnings.append(f"第 {c.number} 条 {stamp(to_ms(a + shift, fps))} {issue}")
        out.append(Cue(c.number, to_ms(a + shift, fps), to_ms(b + shift, fps), text))
    return out, errors, warnings


def parse_insert(spec):
    if not re.fullmatch(r"[0-9]+:[0-9]+", spec):
        raise argparse.ArgumentTypeError("插入格式为 原始帧号:增加帧数")
    at, length = map(int, spec.split(":"))
    if length < 1:
        raise argparse.ArgumentTypeError("增加帧数必须为正整数")
    return at, length


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="UTF-8 SRT 文件")
    parser.add_argument("--fps", required=True, help="实际帧率，例如 25 或 30000/1001")
    parser.add_argument("--insert", action="append", type=parse_insert, default=[],
                        metavar="位置:帧数", help="按原始相对帧号插入，可重复指定")
    parser.add_argument("--clean", action="store_true", help="清理常见句读和已分隔的口头填充音")
    parser.add_argument("-o", "--output", type=Path, help="新 SRT 文件，拒绝覆盖")
    args = parser.parse_args(argv)
    if bool(args.clean or args.insert) != bool(args.output):
        parser.error("只检查时不传 -o。使用 --clean 或 --insert 时必须用 -o 指定新文件")
    try:
        fps = Fraction(args.fps)
        if not 0 < fps <= 1000:
            raise ValueError()
    except (ValueError, ZeroDivisionError):
        parser.error("帧率应大于 0 且不超过 1000，分数帧率请用精确分数")
    try:
        cues = load_srt(args.input)
        out, errors, warnings = transform(cues, fps, args.insert, args.clean)
        for message in errors + warnings:
            print(message, file=sys.stderr)
        print(f"共 {len(cues)} 条，时序或结构错误 {len(errors)} 处，待听校或复核 {len(warnings)} 处")
        if errors:
            return 2
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as dst:
                for c in out:
                    dst.write(f"{c.number}\n{stamp(c.start)} --> {stamp(c.end)}\n{c.text}\n\n")
            print(f"已新建 {args.output}")
        return 1 if warnings else 0
    except FileExistsError:
        print("目标文件已存在，请另选新文件名", file=sys.stderr)
    except (OSError, ValueError) as exc:
        print(f"无法处理字幕，{exc}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
