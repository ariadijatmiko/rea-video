# Remotion 提示词

复刻的最终交付物：一份可以直接贴给 AI 编程助手（Claude Code、Codex、Cursor 等）的提示词，让它用 [Remotion](https://www.remotion.dev)（React 写视频）重做这条片子。

## 怎么出

```bash
rea-video remotion out/ref                                    # 英文提示词（默认）
rea-video remotion out/ref --prompt-lang id                   # 印尼语提示词
rea-video remotion out/ref --brief "换成咖啡产品，文案改成印尼语"   # 要改的地方写在提示词最前面
```

先做完看图复核（`apply-review`）再出：镜头类别、画面描述和复刻提示词都从复核后的结果里取。不生成、不计费。

输出在 `out/ref/remake/remotion/`：

| 文件 | 是什么 |
|---|---|
| `PROMPT.md` | 最终提示词：规格、工程结构、规则、逐镜卡片、声音、验收清单 |
| `data/timeline.json` | 帧级时间线（镜头、字幕样式和位置、贴纸、音效），工程直接 import |
| `public/audio/` | 分离出的音轨和音效切片 |
| `public/footage/` | 代码画不出来的画面（实拍 / AI / 3D / 静图）放这里，缺的先渲染占位 |
| `reference/` | 原片关键帧和贴纸裁图，只用来看，不渲染 |

## 用户怎么用

在 `remake/remotion/` 目录里打开编程助手，说「按 PROMPT.md 做」。缺的素材按提示词末尾的清单放进 `public/footage/`（已经写进 `remake/mine.json` 或 `remake/results.json` 的会自动复制），再跑一次 `rea-video remotion out/ref`。

## 交付时要说清

- 代码渲染、文字、版式、节奏能用代码重做；实拍和 AI 画面仍然要素材，列出缺哪些。
- 音轨来自原片，发布前没有版权就要换。
- Remotion 不是对所有人免费：公司超过一定规模需要商业许可，见 https://www.remotion.dev/license 。
