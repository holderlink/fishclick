# 发布 FishClick 到 DSH 插件市场

## 现状

- 插件已在本机 profile 安装并验证：`fishclick_window` 和 `fishclick_click` 都可调用。
- 公共插件市场发布还差一个**公开源**：npm 包或公共 Git 仓库。
- 当前环境未登录 npm，也没有 GitHub 远端，所以本鲸没有替你发布到公网。

## 方式 A：npm（推荐）

1. 把 `package.json` 的 `name` 改成可公开发布的包名，例如 `fishclick-dsh`（不带 `@local/`）。
2. 登录并发布：

```powershell
npm login
npm publish --access public
```

3. 把 `release/index.json` 里的 `name` 改成同一个包名，`source` 保持：
   ```json
   { "type": "npm" }
   ```
4. 把 `index.json` 和 `icon.svg` 放到一个 https 静态地址（GitHub Pages、对象存储、任意静态站）。
5. DSH：**插件 → 实验性插件 → 自定义插件索引 → 添加索引 URL**，然后在 Discover 里安装。

## 方式 B：公共 Git 仓库

1. 把本目录推到公共 GitHub 仓库。
2. 取完整 commit：

```powershell
git rev-parse HEAD
```

3. 把 `release/index.json` 的 version 改成：

```json
{
  "version": "0.1.0",
  "publishTimestamp": 1795771286,
  "source": {
    "type": "git",
    "url": "https://github.com/<you>/fishclick",
    "commit": "<40 位 commit>",
    "path": "fishclick-plugin"
  },
  "engines": { "dsh": ">=0.2.0" }
}
```

4. 同样把 `index.json` 和 `icon.svg` 放到 https 静态地址，再把索引 URL 加进 DSH。

## 本地安装（已做）

```powershell
# 在 DSH 里：插件 → 添加插件 → 本地目录
# 或：
plugin_manager install_bundle target="D:\工作区\fishclick-plugin"
```

## 发布前检查

- `fishclick_window action="list"` 能列出窗口。
- `fishclick_window action="shot"` 能出 PNG。
- `fishclick_click ... dry_run=true` 能打印屏幕坐标。
- 真点一次，确认窗口被激活、点击落在客户区。
- Windows 上 `pip install pillow`；`FISHCLICK_PYTHON` 可指定解释器。

## 视频

- `fishclick-intro.mp4`：60 秒介绍
- `fishclick-cover.jpg`：封面
- `fishclick-intro.srt`：字幕
