"""构造遥感智能体的最短示例。

默认只构造 Agent 并列出已注册工具，不请求模型。
配置 MODEL 和对应的 API 密钥之后，加上 --run 才会真正跑一次。

    python examples/run_agent.py
    python examples/run_agent.py --run "请调用已注册工具计算 NDVI"
"""

from __future__ import annotations

import argparse

from rs_agent.agent import create_agent, tool_names


def main() -> None:
    parser = argparse.ArgumentParser(description="构造 rs-agent。默认不调用模型。")
    parser.add_argument(
        "--run",
        metavar="PROMPT",
        help="使用环境变量 MODEL 实际运行一次。省略则只打印已注册工具。",
    )
    args = parser.parse_args()
    agent = create_agent()
    names = ", ".join(tool_names(agent)) or "(无)"
    print(f"已注册工具: {names}")
    print(f"模型: {agent.model if agent.model is not None else '(未设置 MODEL)'}")
    if args.run is None:
        print("演练模式：没有请求模型。配置密钥后使用 --run 才会调用。")
        return
    if agent.model is None:
        raise SystemExit("未设置 MODEL，无法运行。请参考 .env.example。")
    result = agent.run_sync(args.run)
    print(result.output)


if __name__ == "__main__":
    main()
