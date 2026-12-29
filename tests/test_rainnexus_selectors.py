"""Capability routes must preserve caller intent before a charged request."""

from unittest.mock import patch

import pytest

from tools.audio.rainnexus_tts import RainNexusTTS
from tools.audio.tts_selector import TTSSelector
from tools.graphics.image_selector import ImageSelector
from tools.graphics.rainnexus_image import RainNexusImage
from tools.video.rainnexus_video import RainNexusH3, RainNexusSeedance
from tools.video.video_selector import VideoSelector


def route(selector, tool, **inputs):
    with (
        patch.dict("os.environ", {"RAINNEXUS_MODEL_API_KEY": "test-only"}),
        patch.object(selector, "_providers", return_value=[tool]),
        patch.object(tool, "run", return_value={}) as run,
    ):
        result = selector.execute(
            {
                "preferred_tool": tool.name,
                "preferred_provider": tool.provider,
                "allowed_providers": [tool.provider],
                "output_path": "out",
                **inputs,
            }
        )
        assert result.success, result.error
        return run.call_args.args[0]


def test_speech_controls():
    assert route(
        TTSSelector(),
        RainNexusTTS(),
        text="Hello",
        voice_id="xiaohe",
        operation="generate",
        output_format="wav",
        speaking_rate=1.25,
        model="IndexTTS-2.5",
    ) == {
        "text": "Hello",
        "voice": "xiaohe",
        "speed": 1.25,
        "service": "indextts",
        "format": "wav",
        "output_path": "out",
    }


def test_local_image_controls():
    assert route(
        ImageSelector(),
        RainNexusImage(),
        prompt="blue",
        image_paths=["a.png"],
        model_name="qwen-image-2.1",
        aspect_ratio="3:4",
        resolution="1K",
        n=1,
    ) == {
        "prompt": "blue",
        "images": ["a.png"],
        "model": "qwen-image-2.1",
        "size": "3:4",
        "resolution": "1k",
        "output_path": "out",
    }


def test_h3_first_and_last_frames():
    assert route(
        VideoSelector(),
        RainNexusH3(),
        reference_image_path="first.png",
        prompt="sunrise",
        last_image_path="last.png",
        duration=5,
        aspect_ratio="16:9",
    ) == {
        "prompt": "sunrise",
        "image_path": "first.png",
        "last_image_path": "last.png",
        "duration": 5,
        "output_path": "out",
    }


def test_seedance_requires_explicit_selection():
    selector = VideoSelector()
    seedance = RainNexusSeedance()
    assert not selector._filter_candidates(
        {"preferred_provider": "rainnexus"}, [seedance]
    )
    assert selector._filter_candidates(
        {"preferred_tool": seedance.name}, [seedance]
    ) == [seedance]


@pytest.mark.parametrize(
    "tool,inputs",
    [
        (RainNexusTTS(), {"voice": "one", "voice_id": "two"}),
        (RainNexusImage(), {"n": 2}),
        (RainNexusH3(), {"aspect_ratio": "9:16"}),
    ],
)
def test_incompatible_controls(tool, inputs):
    with pytest.raises(ValueError):
        tool.adapt_selector_inputs(inputs)


def test_no_credentials_disable_media(monkeypatch):
    for name in ("MODEL_API_KEY", "APP_TOKEN", "APP_KEY", "APP_SECRET"):
        monkeypatch.delenv("RAINNEXUS_" + name, raising=False)
    for tool in (RainNexusH3(), RainNexusImage()):
        assert tool.get_status().name == "UNAVAILABLE"
