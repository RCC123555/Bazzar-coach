# BazaarCoach 大巴扎教练

《The Bazaar》选牌/决策辅助：BepInEx 插件读游戏状态 → 本机 coachd 引擎打分 → HUD 浮窗给出选项百分比与建议。

> 免责：本项目是个人研究 / 与 AI 协作对战的实验，不修改游戏逻辑、不自动操作、不参与联机对抗作弊。请自行评估使用风险。

## 结构

```
engine/        Python 决策引擎（scorer / decision / learning）+ 本机 HTTP 服务 coachd
plugin/        BepInEx 插件（C#）：读状态、调 coachd、IMGUI 浮窗、中英对照
scripts/       数据构建（build_data.py）与探测/录制脚本
tests/         离线测试与回放
data/meta/     构建产物：逐英雄图鉴、原型聚类、过渡/协同统计
tools/typepeek 反射检查辅助小工具（.NET）
weights/       学习权重（v1.json 为基线，state.json 为机器本地状态）
```

## 数据来源

- `The Bazaar/GameData.db`：卡牌/怪物静态数据（只读）。
- `BepInEx/config/BazaarPlusPlus/`：BPP 的 `Builds/builds.json`（社区构筑统计）、`bazaarplusplus.db`（对局快照）。
- 构建脚本默认从 `D:\steam\steamapps\common\The Bazaar` 读取，可用环境变量覆盖。

## 运行

```powershell
# 引擎服务
python engine/coachd.py --port 8765

# 单测
python tests/run_tests.py

# 构建插件（游戏关闭时替换 DLL）
dotnet build plugin/BazaarCoach/BazaarCoach.csproj -c Release
# 输出复制到 The Bazaar/BepInEx/plugins/BazaarCoach/BazaarCoach.dll
```

插件快捷键：F7 展开/收起 HUD，F9 手动探针。

## 备注

- `data/decisions.jsonl`、`data/choices.jsonl`、截图与 ffmpeg 包属于机器本地运行产物，不进仓库（见 `.gitignore`）。
- 不同机器同步后，`weights/state.json` 与本地日志各自独立，避免互相覆盖。
