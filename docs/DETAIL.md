# FishClick 窗口点击

给 Windows agent 用的窗口坐标校准工具：**截图用客户区，点击用同一套像素坐标。**

## 为什么需要它

Agent 常见翻车：

- 截图是 1920×1200，窗口实际是 1536×960，还在屏幕某个偏移位置；
- 按整屏绝对坐标点击，点到别的窗口；
- DPI 125% / 150% 再缩一次；
- 窗口被盖住或最小化，点击落到前台窗口。

FishClick 把三件事绑在一个坐标系里：

1. 只截**客户区**；
2. 截图 `(0,0)` 就是客户区 `(0,0)`；
3. `click` 的 `rel_x/rel_y` 直接用截图上的像素，工具自动加客户区原点。

## 工具

### `fishclick_window`

- `action='list'`：列出可见窗口（HWND、PID、客户区尺寸、原点、标题）
- `action='info'`：看窗口矩形、客户区、原点、DPI
- `action='shot'`：截客户区到 PNG，可加 `--grid` 网格

### `fishclick_click`

- `rel_x/rel_y`：客户区像素坐标
- `norm_x/norm_y`：0..1 归一化坐标
- `uia`：按 UI Automation 控件名点击
- `dry_run`：只打印换算结果，不点

## 推荐流程

```text
fishclick_window action=list
fishclick_window action=info title="记事本"
fishclick_window action=shot title="记事本" out="C:\temp\shot.png" grid=100
看截图，读出目标像素
fishclick_click title="记事本" rel_x=120 rel_y=80 dry_run=true
fishclick_click title="记事本" rel_x=120 rel_y=80
```

**不要**把截图坐标按窗口比例缩放；`shot` 出来的像素就是 `rel_x/rel_y`。

## 运行要求

- Windows
- Python 3.9+
- `pip install pillow`（截图需要）
- 可选 `pip install uiautomation`（`uia` 需要）
- Python 不在 PATH 时，设置环境变量 `FISHCLICK_PYTHON` 指向解释器

插件自带 `vendor/fishclick.py`，不依赖网络，不上传数据。

## 限制

- 最小化窗口抓不到画面，会先尝试恢复。
- 独占全屏、反作弊、安全桌面里的窗口可能点不到。
- 某些游戏用 Raw Input，`mouse_event` 不生效；这类需要驱动级方案。
- `uia` 只对暴露 UI Automation 的程序有效。
