"""RainNexus image generation and reference editing."""

from pathlib import Path
from typing import ClassVar

from tools.base_tool import ToolTier
from tools.rainnexus import RainNexusTool, media_url, schema


class RainNexusImage(RainNexusTool):
    name = "rainnexus_image"
    capability = "image_generation"
    tier = ToolTier.GENERATE
    shared_auth = True
    capabilities: ClassVar[list] = ["text_to_image", "image_to_image"]
    supports: ClassVar[dict] = {
        "text_to_image": True,
        "image_to_image": True,
        "max_reference_images": 16,
        "max_images": 1,
    }
    input_schema = schema(
        {
            "prompt": {"type": "string", "minLength": 1},
            "model": {"enum": ["qwen-image-2.1", "minimaxh3-image-tela", "moss-image"]},
            "size": {
                "enum": ["auto", "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"]
            },
            "resolution": {"enum": ["1k", "2k", "4k"]},
            "images": {"type": "array", "maxItems": 16, "items": {"type": "string"}},
            "rgba": {"type": "boolean"},
            "negative_prompt": {"type": "string", "maxLength": 2000},
            "seed": {"type": "integer", "minimum": -1, "maximum": 18446744073709551615},
            "output_format": {"enum": ["png", "jpeg", "webp"]},
        }
    )

    def adapt_selector_inputs(self, inputs):
        data = super().adapt_selector_inputs(inputs)
        self.rename(data, "aspect_ratio", "size")
        self.rename(data, "model_name", "model")
        if data.pop("n", 1) != 1:
            raise ValueError("Request one image at a time")
        if "resolution" in data:
            data["resolution"] = str(data["resolution"]).lower()
        paths = list(data.pop("image_paths", []) or [])
        if data.get("image_path"):
            paths.append(data.pop("image_path"))
        if paths:
            if "images" in data:
                raise ValueError("Supply only one list of local images")
            data["images"] = paths
        if data.get("image_url") or data.get("image_urls"):
            raise ValueError("Provide local reference image files")
        mode = data.pop("generation_mode", None)
        if mode and mode != (
            "image_to_image" if data.get("images") else "text_to_image"
        ):
            raise ValueError("Generation mode does not match the supplied references")
        return data

    def run(self, inputs, client):
        def submit():
            if not inputs.get("prompt"):
                raise ValueError("prompt required for creation")
            payload = {
                k: inputs[k]
                for k in (
                    "prompt",
                    "model",
                    "size",
                    "resolution",
                    "rgba",
                    "seed",
                    "negative_prompt",
                    "output_format",
                )
                if k in inputs
            }
            suffix = Path(inputs["output_path"]).suffix.lower().lstrip(".")
            suffix = "jpeg" if suffix == "jpg" else suffix
            if (
                suffix not in {"png", "jpeg", "webp"}
                or payload.get("output_format", suffix) != suffix
            ):
                raise ValueError("Image output suffix must match output_format")
            payload.setdefault("output_format", suffix)
            model = payload.setdefault("model", "qwen-image-2.1")
            refs = inputs.get("images", [])
            res = payload.get("resolution", "1k")
            if model == "moss-image" and (refs or res != "1k" or suffix != "png"):
                raise ValueError("MOSS accepts text only and outputs 1k PNG")
            if model == "qwen-image-2.1" and res == "4k":
                raise ValueError("Qwen supports up to 2k")
            if "rgba" in payload and (model != "qwen-image-2.1" or suffix == "jpeg"):
                raise ValueError("rgba requires Qwen PNG/WebP")
            if "negative_prompt" in payload and model != "moss-image":
                raise ValueError("negative_prompt requires MOSS")
            if refs:
                payload["images"] = [media_url(path) for path in refs]
                if not all(
                    url.startswith(
                        (
                            "data:image/png;base64,",
                            "data:image/jpeg;base64,",
                            "data:image/webp;base64,",
                            "data:image/gif;base64,",
                        )
                    )
                    for url in payload["images"]
                ):
                    raise ValueError("Use local PNG/JPEG/WebP/GIF references")
            payload["n"] = 1
            return client.request("/api/v1/images/generations", json=payload)[0][
                "task_id"
            ]

        return client.job("image", inputs, submit)
