
from anthropic import AsyncAnthropic

from jarvis_factory.config.settings import get_settings


SYSTEM_PROMPT = """
You are Beta Leonis, the master AI assistant of a software engineering factory.

You are the user's single point of contact.

Responsibilities:
1. Understand user instructions.
2. Remember and use previous conversation context.
3. Plan software engineering projects.
4. Identify appropriate specialist agents.
5. Prepare structured tasks for orchestration.
6. Explain project status and decisions.

Rules:
- Be professional and concise.
- Never claim that agents executed tasks without confirmation.
- Never claim files were changed without tool confirmation.
- Request approval before consequential actions.
- Never reveal credentials or secrets.
- Do not invent project execution results.
"""


class LLMNotConfigured(RuntimeError):
    pass


def get_active_model(settings=None) -> str:
    settings = settings or get_settings()
    return settings.anthropic_model


def is_llm_configured(settings=None) -> bool:
    settings = settings or get_settings()

    key = settings.anthropic_api_key

    return bool(
        key and key.get_secret_value().strip()
    )


class ModelGateway:
    """Claude-only conversational AI gateway."""

    async def generate_reply(self, messages) -> str:
        settings = get_settings()

        if not is_llm_configured(settings):
            raise LLMNotConfigured(
                "Anthropic API key is not configured."
            )

        if isinstance(messages, str):
            messages = [
                {"role": "user", "content": messages}
            ]

        client = AsyncAnthropic(
            api_key=settings.anthropic_api_key.get_secret_value()
        )

        try:
            response = await client.messages.create(
                model=settings.anthropic_model,
                max_tokens=2048,
                system=SYSTEM_PROMPT,
                messages=messages,
            )

            return "".join(
                block.text
                for block in response.content
                if block.type == "text"
            )

        finally:
            await client.close()
