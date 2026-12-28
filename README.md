# 智驾路测剪辑 · Resolve Roadtest

**Codex Skill　/　1.0.0　/　MIT　/　简体中文**

把一段多机位全程、带时间点的稿件和分开录的声音剪成可跟随路线观看的汽车实测。核心判断很简单，先让人看到难题，再看车如何决定，最后看到它通过。讲解挡住了关键动作，就把动作接回来。只委托某一环时，技能只处理这一环。

## 同事第一次使用

解压后保留整个 `resolve-roadtest` 目录。可让 Codex 直接帮你安装，也可以在解压后的目录中执行以下命令。

```sh
python3 install.py
```

Windows 可用 `py -3 install.py`。默认把必要文件复制到用户级 `~/.agents/skills/resolve-roadtest`，不联网，不覆盖。使用 `$CODEX_HOME/skills` 的环境可改用 `python3 install.py --codex-home`。两种方式选一种即可。也可以按 [Codex 技能目录说明](https://developers.openai.com/codex/skills/) 手动把完整文件夹放在团队仓库的 `.agents/skills/` 内，仅供该项目调用。

新开会话，输入 `$resolve-roadtest`。未看到时检查是否多套了一层同名目录，确认 `resolve-roadtest/SKILL.md` 可读，必要时重启 Codex。

## 复制给 Codex 的三种说法

**首次顺剪**

> 用 $resolve-roadtest 剪这个路测。全程机位已拼好，稿上是全程时间，双横线标同期首尾。先校稿、挑完整配音，做一条新工作线。科普先占位，保留素材里能说明问题的动作。不要导出。

**局部返修**

> 用 $resolve-roadtest 直接改当前工作版本。第二段科普出来还要看见原来的三轮车，等车绕过去再加速。一起顺移后面的字幕、音乐、打码和标记。别动我的片头。

**只做片尾或字幕**

> 用 $resolve-roadtest 给片尾总结垫四个加速高光，保留主持人原声，评分和告别切回本人。再按默认横屏样式检查字幕，保留版本小数点，其他段落不改。

## 准备与边界

- 让助手知道目标工程及时间线、全程的时间基准、稿件、录音和实际可用的音乐音效。已在项目里能找到的内容无需重复整理。首次使用建议先试一个路口。
- 指令和规范可单独使用。工具用 Python 3.9+ 标准库。在本机直接操作 Resolve 时需要应用、已打开的目标工程、本地脚本权限和对应的官方模块或可用图形界面。写入接口按支持 TimelineItem.SetSpeed 等方法的版本设计。不同版本先在可回退样段验证。
- 默认先预检。画面工具只向空区间放选定的静音镜头，不自动组装完整节目。听校、跟踪、混音、动效和字幕样式要由助手在当前制作环境完成。
- 包内只有原创规则、脚本、样式数值、虚构测试素材和单测。未附影片、字体、录音、第三方素材或商业软件。真实工程快照、字幕和备份请留在自己的项目工作区。

## 不开达芬奇也能试

在解压目录里运行，或把下面的命令交给 Codex。输出文件名须未被占用。

```sh
python3 scripts/roadplan.py examples/route.json
python3 scripts/captions.py examples/dialogue.srt --fps 25 --clean --insert 150:25 -o sample-fixed.srt
python3 -m unittest discover -s tests
```

示例主线 980 帧，共 39.2 秒。四条字幕里前两条不移，后两条各顺移一秒。保留「额定功率」和「4.5 分」。测试目录仅随源码分发。

| 想解决的问题 | 入口 |
|---|---|
| 整体剪辑逻辑和节奏 | [技能入口](SKILL.md) · [剪点判断](references/rhythm.md) |
| 工程保护、变速及返修 | [达芬奇操作](references/resolve.md) · [快照与比对](references/probe.md) · [排剪和静音铺画](references/tools.md) |
| 科普、配乐、花字与车牌 | [包装和声音](references/finish.md) |
| 换用团队自己的字幕样式 | [字幕规范](references/subtitles.md) · [参数 JSON](assets/subtitle-style.json) · [字幕工具](references/captions.md) |

## 共享与修改

以 [MIT 许可证](LICENSE) 开放本包的脚本与文档。分发时请保留版权声明和许可文本。若要适配其他栏目，优先调整字幕参数和节奏示例。提交前用虚构数据运行测试，检查目录中没有工程、快照、录音或客户信息。
