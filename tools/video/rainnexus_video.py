"""Independent RainNexus task protocols for MiniMax H3."""

import hashlib
import json
from typing import ClassVar

from tools.base_tool import ToolTier
from tools.rainnexus import RainNexusTool, schema, upload


class RainNexusH3(RainNexusTool):
    name = "rainnexus_h3"
    capability = "video_generation"
    tier = ToolTier.GENERATE
    shared_auth = True
    capabilities: ClassVar[list] = ["image_to_video", "text_to_video"]
    supports: ClassVar[dict] = {
        "first_last_frame": True,
        "text_to_video": True,
        "image_to_video": True,
        "native_audio": True,
    }
    input_schema = schema(
        {
            "model": {"enum": ["minimax-h3-video"]},
            "prompt": {"type": "string", "minLength": 1},
            "image_path": {"type": "string"},
            "last_image_path": {"type": "string"},
            "resolution": {"enum": ["480p", "720p", "1080p"]},
            "duration": {"type": "integer", "minimum": 1, "maximum": 15},
            "seed": {"type": "integer", "minimum": -1, "maximum": 9223372036854775807},
            "idempotency_key": {"type": "string", "pattern": "^[!-~]{1,128}$"},
        }
    )

    def adapt_selector_inputs(self, inputs):
        data = super().adapt_selector_inputs(inputs)
        self.rename(data, "reference_image_path", "image_path")
        self.rename(data, "end_image_path", "last_image_path")
        operation = data.pop("operation", None)
        if operation and operation != (
            "image_to_video" if data.get("image_path") else "text_to_video"
        ):
            raise ValueError("H3 operation does not match the first frame")
        if data.pop("aspect_ratio", "16:9") != "16:9":
            raise ValueError("H3 requires 16:9")
        return data

    def run(self, inputs, client):
        def submit():
            resolution, duration = (
                inputs.get("resolution", "480p"),
                inputs.get("duration", 5),
            )
            if resolution == "1080p" and duration > 8:
                raise ValueError("H3 1080p supports 1-8 seconds")
            parameters = {
                "prompt": inputs["prompt"],
                "resolution": resolution,
                "duration": duration,
            }
            if "seed" in inputs:
                parameters["seed"] = inputs["seed"]
            files = {}
            if "image_path" in inputs:
                files["first_frame"] = upload(inputs["image_path"], 32 * 1024 * 1024)
            if "last_image_path" in inputs:
                if not files:
                    raise ValueError("last frame requires first frame")
                files["last_frame"] = upload(
                    inputs["last_image_path"], 32 * 1024 * 1024
                )
            if any(
                value[2] not in {"image/png", "image/jpeg", "image/webp"}
                for value in files.values()
            ):
                raise ValueError("H3 requires PNG/JPEG/WebP")
            key = (
                inputs.get("idempotency_key")
                or hashlib.sha256(
                    json.dumps(inputs, sort_keys=True).encode()
                ).hexdigest()
            )
            return client.request(
                "/api/minimaxh3-video/v1/videos",
                **(
                    {"data": {"parameters": json.dumps(parameters)}, "files": files}
                    if files
                    else {"json": parameters}
                ),
                headers={"Idempotency-Key": key},
            )["id"]

        return client.job("h3", inputs, submit)
