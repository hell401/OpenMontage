"""RainNexus digital-human lip sync from a source video and audio."""

from typing import ClassVar

from tools.base_tool import ToolTier
from tools.rainnexus import RainNexusTool, schema, upload


class RainNexusAvatar(RainNexusTool):
    name = "rainnexus_avatar"
    capability = "avatar"
    tier = ToolTier.GENERATE
    capabilities: ClassVar[list] = ["lip_sync"]
    supports: ClassVar[dict] = {"audio_to_video": True, "image_to_video": False}
    input_schema = schema(
        {
            "audio_path": {"type": "string"},
            "video_path": {"type": "string"},
            "steps": {"type": "integer", "minimum": 1},
            "ifface": {"type": "boolean"},
            "if_gfpgan": {"type": "boolean"},
            "sface": {"type": "string"},
            "low": {"type": "number"},
            "face_id": {"type": "integer", "minimum": 0},
        }
    )

    def run(self, inputs, client):
        def submit():
            data = {
                k: str(inputs[k]).lower()
                if isinstance(inputs[k], bool)
                else str(inputs[k])
                for k in ("steps", "ifface", "if_gfpgan", "sface", "low", "face_id")
                if k in inputs
            }
            return client.request(
                "/api/digital-human/tasks",
                data=data,
                files={
                    "audio_file": upload(inputs["audio_path"]),
                    "video_file": upload(inputs["video_path"]),
                },
            )["task_id"]

        return client.job("avatar", inputs, submit)
