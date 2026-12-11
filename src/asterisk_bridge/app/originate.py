"""Click-to-call через AMI: звоним оператору, после ответа — второму номеру."""
from __future__ import annotations

import asyncio

from ..ami.client import AmiClient, AmiError


def make_originate(config):
    def originate(first: str, second: str) -> None:
        async def run() -> None:
            ast = config.asterisk
            async with AmiClient(
                ast.ami_host, ast.ami_port, ast.ami_user, ast.ami_password
            ) as ami:
                response = await ami.action(
                    "Originate",
                    Channel=f"Local/{first}@from-internal",
                    Application="Dial",
                    Data=f"Local/{second}@from-internal,30,t",
                    Timeout="30000",
                    Async="true",
                )
                if response.get("Response") != "Success":
                    raise AmiError(response.get("Message", "Originate отклонён"))

        asyncio.run(run())

    return originate
