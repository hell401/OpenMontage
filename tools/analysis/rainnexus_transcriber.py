"""MOSS diarized transcription: segment timestamps, never word alignment."""

import json
from typing import ClassVar

from tools.base_tool import ResumeSupport, ToolTier
from tools.rainnexus import RainNexusTool, schema, upload, write_bytes


class RainNexusTranscriber(RainNexusTool):
    name = "rainnexus_transcriber"
    capability = "analysis"
    tier = ToolTier.ANALYZE
    resume_support = ResumeSupport.NONE
    capabilities: ClassVar[list] = ["transcribe", "diarization", "segment_timestamps"]
    supports: ClassVar[dict] = {"word_timestamps": False, "diarization": True}
    input_schema = schema(
        {
            "input_path": {"type": "string"},
            "max_completion_tokens": {"type": "integer", "minimum": 1},
        },
        ["input_path"],
        recoverable=False,
    )

    def run(self, inputs, client):
        data = {
            "model": "moss-td",
            "response_format": "diarized_json",
            "temperature": "0",
        }
        if "max_completion_tokens" in inputs:
            data["max_completion_tokens"] = str(inputs["max_completion_tokens"])
        result = client.request(
            "/api/moss-transcription/v1/audio/transcriptions",
            data=data,
            files={"file": upload(inputs["input_path"])},
        )
        write_bytes(
            inputs["output_path"],
            json.dumps(result, ensure_ascii=False, indent=2).encode(),
        )
        return {
            **result,
            "timestamp_granularity": "segment",
            "output_path": inputs["output_path"],
        }
