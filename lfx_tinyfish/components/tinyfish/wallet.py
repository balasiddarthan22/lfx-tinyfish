"""TinyFish Wallet: show the remaining balance, handy for a cost line in a demo."""

from __future__ import annotations

import asyncio
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import MessageTextInput, Output, SecretStrInput
from lfx.schema.message import Message

from lfx_tinyfish._common import make_client, resolve_api_key


class TinyFishWalletComponent(Component):
    display_name = "TinyFish Wallet"
    description = "Reads your TinyFish wallet balance. Free to call."
    documentation = "https://docs.tinyfish.ai"
    icon = "wallet"
    name = "TinyFishWallet"

    inputs = [
        SecretStrInput(name="api_key", advanced=True, display_name="TinyFish API Key", required=False,
                       info="Leave empty to use the TINYFISH_API_KEY environment variable."),
        # Langflow only offers Tool Mode when there is an input an AI can fill. It is not used.
        MessageTextInput(name="reason", display_name="Reason", tool_mode=True, advanced=True,
                         info="Optional note on why the balance is being checked."),
    ]
    outputs = [Output(display_name="Balance", name="balance", method="tinyfish_wallet")]

    def _make_client(self) -> Any:
        return make_client(resolve_api_key(self.api_key))

    async def balance(self) -> Message:
        w = await asyncio.to_thread(lambda: self._make_client().wallet.get())
        text = f"{w.available_balance} {w.currency}"
        self.status = text
        return Message(text=text)

    # Langflow names the tool after the method, and shows that name in the chat while it runs.
    async def tinyfish_wallet(self) -> Message:
        return await self.balance()
