import argparse
import os

from core.context import ContextManager
from core.model import ModelClient, ModelError
from core.runtime import Agent, Limit, Offline
from core.tools import ADD, Registry


def main() -> None:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--model")
    mode.add_argument("--offline", action="store_true")
    parser.add_argument("--prompt")
    backend = parser.add_mutually_exclusive_group()
    backend.add_argument("--mcp", action="store_true")
    backend.add_argument("--isolated", action="store_true")
    args = parser.parse_args()
    try:
        model = (
            Offline()
            if args.offline
            else ModelClient(
                args.model,
                protocol=os.getenv("MODEL_PROTOCOL", "openai"),
                stream=os.getenv("MODEL_STREAM") == "1",
            )
        )
        tool = ADD
        if args.mcp:
            from core.mcp_client import MCP_ADD

            tool = MCP_ADD
        if args.isolated:
            from core.isolation import ISOLATED_ADD

            tool = ISOLATED_ADD
        print(
            "Agent:",
            Agent(
                model,
                Registry(tool),
                context=ContextManager.configured(args.model or "offline"),
                decisions=not args.offline,
            ).run(args.prompt or input("You: ")),
        )
    except (ModelError, Limit, ValueError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
