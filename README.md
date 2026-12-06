# DSH-MODELING

SolidWorks 自动化研究、插件工程与 API 地基资料。

## 内容

| 路径 | 说明 |
|---|---|
| [`dsh-sw-forge/`](dsh-sw-forge/) | 主体工程：4 个 SolidWorks 插件包、23 个工具（core / surface / mesh / param），共享单条 Python 通道 |
| [`dsh-sw-forge/docs/`](dsh-sw-forge/docs/) | SolidWorks 2024 API 反射索引：`api-index.json`（1012 接口 / 16319 方法）、`SW2024-API-MAP.md` |
| [`assets/plans/`](assets/plans/) | gate 包设计草稿与代码草稿 |
| [`lessons/`](lessons/) | API 地基构建与链路冒烟复盘 |

## 状态

- core 包的 `sw_status` / `sw_new` / `sw_open` 已实机验证；其余 20 个工具尚未在真机 SolidWorks 上验证。
- 工作区根目录下的 `assets/community-plugins/` 与 `assets/samples/` 是第三方参考实现与二进制样本，未纳入版本库（见 `.gitignore`）。

## 上游

- [DeepSeek Harness](https://github.com/deepseek-ai/DeepSeek-Harness) —— 插件运行时
- [solidworks-automation-skill](https://github.com/wzyn20051216/solidworks-automation-skill) —— 第三方参考实现
