# rs-agent

遥感行业智能体的起步仓库。它用 [Pydantic AI](https://ai.pydantic.dev/) 搭好 Agent、工具注册和命令行，方便以后把遥感方法接到模型上。

当前没有真实遥感算法。栅格、影像和指数计算都放在 `src/rs_agent/tools/` 的普通 Python 函数里。示例函数 `compute_ndvi` 会直接抛出 `NotImplementedError`，不会编造栅格结果。

## 环境

- Python 3.11 或更高版本
- 依赖仅有 `pydantic-ai==2.77.0`（2026-11-28 在 PyPI 上的当前稳定版）

不使用 Pydantic AI Gateway、Logfire 或 pydantic-ai-harness。模型标识和 API 密钥只从环境变量读取。

## 安装

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

要跑测试，再加上开发依赖：

```bash
pip install -e ".[dev]"
```

使用 uv 时：

```bash
uv venv
source .venv/bin/activate
uv pip install -e ".[dev]"
```

## 配置

复制 `.env.example` 为 `.env`，填写模型标识和密钥。`.env` 已被 git 忽略。

```bash
cp .env.example .env
set -a
source .env
set +a
```

| 变量 | 作用 |
| --- | --- |
| `MODEL` | Pydantic AI 的模型标识，例如 `openai:gpt-4.1` |
| `OPENAI_API_KEY` | 使用 `openai:` 模型时的密钥。Pydantic AI 会自行读取 |

没有这些变量时，仍可以构造 Agent、列出工具、运行单元测试，但不能向模型发请求。

## 运行

单次提问：

```bash
rs-agent "请调用已注册工具，根据红光和近红外波段计算 NDVI"
```

简易 REPL（空行忽略，输入 `exit` 或 `quit` 退出）：

```bash
rs-agent
```

也可以：

```bash
python -m rs_agent.cli "你的提问"
python examples/run_agent.py
```

`examples/run_agent.py` 默认是演练：只构造 Agent 并打印已注册工具。确认 `MODEL` 和密钥可用后，才加上 `--run`：

```bash
python examples/run_agent.py --run "请调用已注册工具计算 NDVI"
```

Agent 的说明要求模型：做栅格或地理空间计算时必须调用已注册工具，工具尚未实现或失败时如实说明，不要编造栅格结果。

## 测试

```bash
pytest
```

这些测试不调用大模型，也不需要 API 密钥。它们检查占位工具会失败、工具已注册到 Agent，以及模型标识来自 `MODEL`。

## 以后如何登记一个遥感方法

1. 在 `src/rs_agent/tools/` 写一个普通函数，例如 `src/rs_agent/tools/indices.py` 里的 `compute_ndvi`。用 Google 风格 docstring 写清参数和返回值，Pydantic AI 会把说明交给模型。
2. 算法还没写好时，直接 `raise NotImplementedError`。不要返回假的栅格、统计值或文件路径。
3. 工具模块不要导入 `Agent`，也不要导入 `pydantic_ai`。工具保持为普通函数，便于单独测试。
4. 在 `src/rs_agent/agent.py` 的 `tools=[...]` 里加上这个函数。这是官方的注册方式，见 [Function Tools](https://ai.pydantic.dev/tools/)。
5. 在 `tests/test_tools.py` 补一个不访问模型的单元测试。

注册位置如下：

```python
from rs_agent.tools.indices import compute_ndvi

agent = Agent(
    model,  # 来自环境变量 MODEL
    instructions=INSTRUCTIONS,
    tools=[compute_ndvi],
)
```
