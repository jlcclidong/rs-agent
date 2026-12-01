"""薄命令行：执行一次提问，或进入简易 REPL。"""

from __future__ import annotations

import argparse
import sys

from pydantic_ai import Agent

from rs_agent.agent import create_agent


def _require_model(agent: Agent) -> None:
    if agent.model is None:
        raise SystemExit(
            "未设置 MODEL。请参考 .env.example 配置模型标识和对应的 API 密钥。"
        )


def run_prompt(agent: Agent, prompt: str) -> str:
    """同步跑一轮对话。调用方需要已经配置模型。"""
    _require_model(agent)
    result = agent.run_sync(prompt)
    return str(result.output)


def _repl(agent: Agent) -> int:
    _require_model(agent)
    print("rs-agent。输入 exit 或 quit 退出。")
    while True:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        text = line.strip()
        if text.lower() in {"exit", "quit"}:
            return 0
        if not text:
            continue
        print(run_prompt(agent, text))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rs-agent",
        description="遥感行业智能体命令行。给出提问则运行一次，否则进入简易 REPL。",
    )
    parser.add_argument(
        "prompt",
        nargs="*",
        help="单次提问。省略则进入 REPL。",
    )
    args = parser.parse_args(argv)
    agent = create_agent()
    if args.prompt:
        print(run_prompt(agent, " ".join(args.prompt)))
        return 0
    return _repl(agent)


if __name__ == "__main__":
    sys.exit(main())
