"""RainNexus speech synthesis and explicitly selected reference-voice modes."""

import base64
import io
import wave
from typing import ClassVar

from tools.base_tool import ResumeSupport, ToolTier
from tools.rainnexus import RainNexusTool, schema, upload, write_bytes


def wav(pcm, rate):
    if not pcm or len(pcm) % 2:
        raise ValueError("Invalid PCM audio")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(pcm)
    return buffer.getvalue()


class RainNexusTTS(RainNexusTool):
    name = "rainnexus_tts"
    capability = "tts"
    tier = ToolTier.VOICE
    resume_support = ResumeSupport.NONE
    shared_auth = True
    capabilities: ClassVar[list] = ["text_to_speech", "voice_cloning"]
    supports: ClassVar[dict] = {"voice_cloning": True, "music_generation": False}
    _MODEL_ALIASES: ClassVar[dict] = {
        "IndexTTS-2.5": "indextts",
        "indextts": "indextts",
        "cosyvoice3": "cosyvoice3",
        "voxcpm2": "voxcpm2",
        "omnivoice": "omnivoice",
    }

    def adapt_selector_inputs(self, inputs):
        data = super().adapt_selector_inputs(inputs)
        self.rename(data, "voice_id", "voice")
        self.rename(data, "speaking_rate", "speed")
        self.rename(data, "instructions", "instruction")
        self.rename(data, "model_id", "model")
        if "model" in data:
            if data["model"] not in self._MODEL_ALIASES:
                raise ValueError("Unsupported speech model")
            data["model"] = self._MODEL_ALIASES[data["model"]]
            self.rename(data, "model", "service")
        if "output_format" in data:
            fmt = str(data["output_format"]).lower().split("_")[0]
            data["output_format"] = "wav" if fmt in {"wav", "riff", "pcm"} else fmt
            self.rename(data, "output_format", "format")
        return data

    input_schema = schema(
        {
            "text": {"type": "string", "minLength": 1},
            "service": {"enum": ["indextts", "cosyvoice3", "voxcpm2", "omnivoice"]},
            "voice": {"type": "string"},
            "reference_audio_path": {"type": "string"},
            "reference_text": {"type": "string"},
            "instruction": {"type": "string"},
            "language": {
                "enum": [
                    "zh",
                    "en",
                    "ja",
                    "ko",
                    "de",
                    "es",
                    "fr",
                    "it",
                    "ru",
                    "ar",
                    "yue",
                ]
            },
            "format": {"enum": ["mp3", "wav"]},
            "speed": {"type": "number", "exclusiveMinimum": 0},
            "normalize": {"type": "boolean"},
        },
        ["text"],
        recoverable=False,
    )

    def run(self, inputs, client):
        service, text = inputs.get("service", "indextts"), inputs["text"]
        reference, voice = inputs.get("reference_audio_path"), inputs.get("voice")
        fmt = inputs.get("format", "wav")
        instruction = inputs.get("instruction", "")
        if service == "indextts":
            speed = inputs.get("speed", 1)
            lang = inputs.get("language", "zh").upper()
            if (
                reference
                or instruction
                or "normalize" in inputs
                or "reference_text" in inputs
                or fmt != "wav"
                or len(text) > 2000
                or not 0.5 <= speed <= 2
                or lang not in {"ZH", "EN", "JA", "ES", "AR", "YUE"}
            ):
                raise ValueError(
                    "IndexTTS requires preset voice, supported language, speed 0.5–2 and WAV"
                )
            audio = client.request(
                "/api/indextts/audio/speech",
                raw=True,
                json={
                    "model": "IndexTTS-2.5",
                    "input": text,
                    "voice": voice or "xiaohe",
                    "lang": lang,
                    "speed": speed,
                    "response_format": "wav",
                    "stream": False,
                },
            )
            write_bytes(inputs["output_path"], audio)
            return {
                "output_path": inputs["output_path"],
                "service": service,
                "format": fmt,
            }
        if bool(reference) == bool(voice):
            raise ValueError("Select exactly one of voice or reference_audio_path")
        if "reference_text" in inputs and not reference:
            raise ValueError("reference_text requires reference audio")
        native_cosy = service == "cosyvoice3" and (
            reference or instruction or "speed" in inputs
        )
        if "speed" in inputs and not native_cosy:
            raise ValueError("Only CosyVoice native speech supports numeric speed")
        if "normalize" in inputs and not native_cosy and service != "voxcpm2":
            raise ValueError("normalize is unsupported on this route")
        if native_cosy:
            if fmt != "wav" or inputs.get("language"):
                raise ValueError(
                    "CosyVoice native speech requires WAV and no language selector"
                )
            if instruction and inputs.get("reference_text"):
                raise ValueError("instruct2 does not accept reference_text")
            fields = {
                "tts_text": text,
                "stream": "false",
                "speed": str(inputs.get("speed", 1)),
                "text_frontend": str(inputs.get("normalize", True)).lower(),
            }
            if voice:
                fields["zero_shot_spk_id"] = voice
            files = (
                {"prompt_wav": upload(reference, 32 * 1024 * 1024)} if reference else {}
            )
            mode = (
                "inference_instruct2"
                if instruction
                else "inference_cross_lingual"
                if reference and not inputs.get("reference_text")
                else "inference_zero_shot"
            )
            if instruction:
                fields["instruct_text"] = instruction
            elif inputs.get("reference_text"):
                fields["prompt_text"] = inputs["reference_text"]
            audio = wav(
                client.request(
                    f"/api/cosyvoice3/{mode}", data=fields, files=files, raw=True
                ),
                24000,
            )
        elif reference and service == "voxcpm2":
            if inputs.get("language") or "reference_text" in inputs:
                raise ValueError(
                    "VoxCPM cloning uses text language without a reference transcript"
                )
            file = upload(reference, 32 * 1024 * 1024)
            payload = {
                "target_text": f"({instruction}){text}" if instruction else text,
                "ref_audio_wav_base64": base64.b64encode(file[1]).decode(),
                "ref_audio_wav_format": str(reference).rsplit(".", 1)[-1].lower(),
                "response_format": "pcm" if fmt == "wav" else "mp3",
                "normalize": inputs.get("normalize", False),
            }
            audio = client.request("/api/voxcpm2/generate", json=payload, raw=True)
            if fmt == "wav":
                audio = wav(audio, 48000)
        elif reference and service == "omnivoice":
            if fmt != "wav":
                raise ValueError("OmniVoice clone returns WAV")
            fields = {"text": text}
            for key, value in (
                ("instruct", instruction),
                ("ref_text", inputs.get("reference_text")),
                ("lang", inputs.get("language")),
            ):
                if value:
                    fields[key] = value
            audio = client.request(
                "/api/omnivoice/speech",
                data=fields,
                files={"ref_audio": upload(reference, 32 * 1024 * 1024)},
                raw=True,
            )
        else:
            lang = inputs.get("language")
            prefix = f"/api/{service}" + (
                f"/{lang}" if lang and service != "omnivoice" else ""
            )
            payload = {
                "input": text,
                "voice": voice,
                "response_format": fmt,
            }
            if instruction:
                payload["instructions" if service == "omnivoice" else "instruction"] = (
                    instruction
                )
            if service == "omnivoice" and lang:
                payload["lang"] = lang
            if "normalize" in inputs:
                payload["normalize"] = inputs["normalize"]
            audio = client.request(prefix + "/audio/speech", json=payload, raw=True)
        write_bytes(inputs["output_path"], audio)
        return {"output_path": inputs["output_path"], "service": service, "format": fmt}
