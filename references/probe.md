# 只读核对时间线

在 Skill 目录运行。只在读取快照时需要本机已打开目标时间线、可用的本地脚本接口与官方 Python 模块。脚本从常规安装位置、`RESOLVE_SCRIPT_API` 或 Python 模块路径查找，也可在 `snapshot` 后传 `--modules` 指定官方 Modules 目录。导入失败时检查官方库位置与 `RESOLVE_SCRIPT_LIB`。模块目录只用可信的本机安装包。

```sh
python3 scripts/resolve_probe.py snapshot -o before.json
# 在剪辑完成后再拍一次
python3 scripts/resolve_probe.py snapshot -o after.json
python3 scripts/resolve_probe.py diff before.json after.json --allow V6,V7 --within 1150:1275 --keep-markers
```

示例只允许 V6 和 V7 改动，变更前后的片段都须完整落在绝对帧区间 `[1150,1275)`，并保持时间线标记不变。起始时间码不为零时，要把相对帧加上 `timeline.start`。若插入了 50 帧，改用 `--delta 50` 并将检查范围延至受影响的片尾。不传 `--allow` 就只报告轨道变动，不限制轨号。轨道开关和名称按整轨比较。

快照记录当前工程、时间线及媒体标识，轨道状态，片段、字幕和标记。标记键为相对时间线起点的帧偏移，源入出帧保留 Resolve 原始值，`speed` 是百分比，仅时间线上的片段起止按左闭右开计算。旧版接口缺少的可选字段为 `null`。快照可能含工程名、字幕正文、标记备注等私有内容，保存在本机项目工作目录，勿加入开源包。

`diff` 离线运行。默认检查工程和时间线 ID、画幅、帧率、起点、总时长与片段边界。退出码 0 表示满足指定条件，1 表示有差异违规，2 表示参数、接口或快照无效。替换片段会同时计为一条旧项和一条新项。快照不能替代工程备份，也不能判断字幕字形、音画同步、跟踪精度和所有特效是否正常。
