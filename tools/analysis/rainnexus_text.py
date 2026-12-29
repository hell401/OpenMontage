"""Plain-text drafting; deliberately not a tool-calling Agent runtime."""

import json
from typing import ClassVar

from tools.base_tool import ResumeSupport, ToolTier
from tools.rainnexus import RainNexusTool, schema, write_bytes


class RainNexusText(RainNexusTool):
    name = "rainnexus_text"
    capability = "text_generation"
    tier = ToolTier.GENERATE
    model_auth = True
    resume_support = ResumeSupport.NONE
    capabilities: ClassVar[list] = ["text_completion"]
    supports: ClassVar[dict] = {"tool_calling": False, "streaming": False}
    input_schema = schema(
        {
            "model": {"type": "string", "minLength": 1},
            "messages": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "required": ["role", "content"],
                    "additionalProperties": False,
                    "properties": {
                        "role": {"enum": ["system", "user", "assistant"]},
                        "content": {"type": "string"},
                    },
                },
            },
            "max_tokens": {"type": "integer", "minimum": 1, "maximum": 4096},
            "temperature": {"type": "number", "minimum": 0, "maximum": 2},
        },
        ["model", "messages"],
        recoverable=False,
    )

    def run(self, inputs, client):
        payload = {
            key: inputs[key]
            for key in ("model", "messages", "max_tokens", "temperature")
            if key in inputs
        }
        payload.setdefault("max_tokens", 512)
        result = client.request("/v1/chat/completions", model=True, json=payload)
        write_bytes(
            inputs["output_path"],
            json.dumps(result, ensure_ascii=False, indent=2).encode(),
        )
        return {
            "output_path": inputs["output_path"],
            "usage": result.get("usage"),
            "choices": result.get("choices"),
        }
