# CodeGuard — AI 驱动的代码审查与自动修复 Agent

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Claude](https://img.shields.io/badge/powered%20by-Claude%20API-orange)](https://www.anthropic.com/claude)

**CodeGuard** 是一个智能代码审查 Agent，利用 Claude API 自动扫描 git diff，识别 Bug、安全漏洞、性能问题和风格违规，并可自动修复简单问题。

## 核心特性

- **多维度分析** — 检测 Bug、安全漏洞（OWASP Top 10）、性能瓶颈、风格违规、拼写错误
- **智能自动修复** — 带安全护栏的自动修复（仅限拼写/风格类低风险问题）
- **Prompt Caching** — 利用 Anthropic prompt caching 节省约 70% 输入 Token 成本
- **并行处理** — 大 diff 自动分块并行审查，提升速度
- **结构化报告** — 支持 JSON、Markdown、Rich 终端三种输出
- **Rich CLI** — 美观的终端 UI：语法高亮、严重程度彩色标记、进度条
- **15+ 语言支持** — Python, JavaScript, TypeScript, Go, Rust, Java, C/C++, Ruby, PHP 等

## 快速开始

### 1. 安装

```bash
git clone https://github.com/yourusername/codeguard.git
cd codeguard
pip install -e .
```

### 2. 配置

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
# 或: cp .env.example .env 并编辑 .env
```

### 3. 审查代码

```bash
codeguard review                  # 审查暂存区变更
codeguard review --unstaged       # 审查工作区变更
codeguard review --commit HEAD~1  # 审查指定 commit
codeguard review --diff-file changes.patch  # 审查 patch 文件
codeguard review --output json --save       # 输出 JSON 并保存
```

### 4. 自动修复

```bash
codeguard fix --report-file reports/codeguard_report_xxx.json       # 预览修复（dry-run）
codeguard fix --report-file reports/codeguard_report_xxx.json --apply --yes  # 应用修复
```

### 5. 演示模式（无需 API Key）

```bash
codeguard demo
```

## 配置说明

配置文件 `config.yaml`：

```yaml
api:
  model: "claude-sonnet-4-6"    # 模型选择
  max_tokens: 4096               # 单次请求最大 Token
  temperature: 0.2               # 低温度保证一致性

cache:
  enabled: true                  # 启用 prompt caching
  ttl_seconds: 300               # 缓存有效期（5分钟）

review:
  chunk_max_lines: 500           # 每次 API 调用行数上限
  max_concurrent_requests: 4     # 并行请求数
  categories:                    # 检测类别
    - bug
    - security
    - performance
    - style
    - typo

fix:
  auto_fix_severities: [info, low]       # 仅修复低风险问题
  auto_fix_categories: [style, typo]     # 仅修复安全类别
  require_confirmation: true             # 应用前确认
```

## 问题分类与严重程度

| 类别 | 说明 | 可自动修复 |
|------|------|:---:|
| `bug` | 逻辑错误、空指针、竞态条件 | 否 |
| `security` | SQL 注入、XSS、硬编码密钥 | 否 |
| `performance` | N+1 查询、低效算法 | 否 |
| `style` | 命名、格式、类型注解 | 是 |
| `typo` | 标识符/注释拼写错误 | 是 |

| 严重程度 | 含义 |
|----------|------|
| `critical` | 导致崩溃/数据丢失 — **合并前必须修复** |
| `high` | 严重影响正确性或安全性 |
| `medium` | 代码异味或轻微 Bug |
| `low` | 风格或轻微效率问题 |
| `info` | 观察与建议 |

## 架构设计

```
git diff → Diff 解析器 → 智能分块(500行/批) → 并行 API 调用(AnthropicClient)
→ 审查 Agent(去重/过滤/排序) → ReviewReport → 终端/JSON/Markdown
→ (可选) 修复 Agent(仅 style/typo) → FixResult[]
```

### Prompt Caching 策略

1. **System prompt** (~2,000 tokens) — 缓存，极少变化
2. **Few-shot 示例** (~1,500 tokens) — 缓存，保证输出格式一致
3. **Diff 块** (可变) — 不缓存，每次唯一

**预期节省**：输入 Token 成本降低约 70%，缓存读取部分实际成本约 $0.30/MTok（vs 原价 $3/MTok）。

### 安全设计 — 自动修复护栏

- **仅修复** `style`/`typo` 类别且严重程度为 `low`/`info` 的问题
- **绝不触碰** 安全漏洞、逻辑 Bug、性能问题
- **Python 语法验证** 后才应用
- **默认需确认**（`--yes` 跳过）
- **Human-in-the-Loop** — 所有修复可审查后再应用

## Token 用量估算

| 场景 | 文件数 | 变更行数 | 输入 Token | 输出 Token | 预估费用 |
|------|--------|----------|-----------|-----------|----------|
| 小 PR | 1-3 | ~50 | ~3,000 | ~500 | ~$0.01 |
| 中 PR | 5-10 | ~200 | ~8,000 | ~1,500 | ~$0.03 |
| 大 PR | 15+ | ~500 | ~20,000 | ~4,000 | ~$0.07 |

*启用 prompt caching，基于 Claude Sonnet 4.6 定价估算。*

## 项目结构

```
codeguard/
├── src/codeguard/
│   ├── cli.py               # CLI 入口
│   ├── agent/               # 审查/修复/缓存 Agent
│   ├── api/                 # Anthropic SDK 封装 + Prompt
│   ├── scanners/            # Git diff 解析 + 上下文
│   ├── models/              # Pydantic 数据模型
│   └── utils/               # 配置 + 日志
├── tests/                   # 单元测试（Mock Client）
├── config.yaml              # 默认配置
└── pyproject.toml           # 构建配置
```

## License

MIT — 详见 [LICENSE](LICENSE)。

---

**技术栈**: [Claude API](https://www.anthropic.com/claude) • [Rich](https://rich.readthedocs.io/) • [Click](https://click.palletsprojects.com/) • [Pydantic](https://docs.pydantic.dev/)
