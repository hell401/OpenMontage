"""Shared RainNexus transport and recoverable jobs; never retry paid creation."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import mimetypes
import os
import time
from abc import abstractmethod
from pathlib import Path
from typing import ClassVar
from urllib.parse import quote, urlsplit

import requests

from tools.base_tool import (
    BaseTool,
    Determinism,
    ResourceProfile,
    ResumeSupport,
    ToolResult,
    ToolRuntime,
    ToolStability,
    ToolStatus,
)
from tools.provider_jobs import download, save_job
from tools.provider_pricing import PriceQuoteRequired


class RainNexusError(RuntimeError):
    def __init__(self, code, status=None):
        self.code, self.status = code, status
        super().__init__(f"RainNexus: {code}" + (f" (HTTP {status})" if status else ""))


class Client:
    def __init__(self):
        self.base = os.getenv(
            "RAINNEXUS_BASE_URL", "https://nexus.raindroprule.com"
        ).rstrip("/")
        parsed = urlsplit(self.base)
        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username
        ):
            raise ValueError("RAINNEXUS_BASE_URL must be an HTTPS origin")
        self.app_token = os.getenv("RAINNEXUS_APP_TOKEN", "")
        self.billing_blocked = False

    def token(self, model=False):
        if model:
            return credential("RAINNEXUS_MODEL_API_KEY")
        if not self.app_token:
            data = self.request(
                "/api/auth/login",
                auth=False,
                json={
                    "app_key": credential("RAINNEXUS_APP_KEY"),
                    "app_secret": credential("RAINNEXUS_APP_SECRET"),
                },
            )
            self.app_token = data.get("token", "")
            if not self.app_token:
                raise RainNexusError("missing_token")
        return self.app_token

    def request(
        self, path, *, model=False, auth=True, method=None, raw=False, **kwargs
    ):
        if self.billing_blocked:
            raise RainNexusError("insufficient_balance", 402)
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("API paths must be relative")
        headers = kwargs.pop("headers", {})
        if auth:
            shared = path.startswith(
                ("/api/v1/", "/api/minimaxh3-video/", "/api/indextts/")
            )
            headers["Authorization"] = "Bearer " + self.token(
                model or (shared and bool(os.getenv("RAINNEXUS_MODEL_API_KEY")))
            )
        method = method or (
            "POST" if any(k in kwargs for k in ("json", "data", "files")) else "GET"
        )
        try:
            response = requests.request(
                method,
                self.base + path,
                headers=headers,
                timeout=600,
                allow_redirects=False,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise RainNexusError("request_result_unknown_do_not_resubmit") from exc
        if response.status_code == 402:
            self.billing_blocked = True
            raise RainNexusError("insufficient_balance", 402)
        if not 200 <= response.status_code < 300:
            raise RainNexusError("http_error", response.status_code)
        if raw:
            if not response.content:
                raise RainNexusError("empty_audio")
            return response.content
        try:
            result = response.json()
        except ValueError as exc:
            raise RainNexusError("invalid_json") from exc
        if not isinstance(result, dict):
            raise RainNexusError("invalid_response")
        if "code" in result:
            if result["code"] not in (0, 200):
                if result["code"] == 402:
                    self.billing_blocked = True
                    raise RainNexusError("insufficient_balance", 402)
                raise RainNexusError("provider_error")
            return result.get("data")
        return result

    def job(self, service, inputs, submit):
        """Persist submission intent, then ID. Same output resumes, never recreates."""
        output = Path(inputs["output_path"])
        job_path = output.with_name(output.name + ".rainnexus.json")
        fingerprint = hashlib.sha256(
            json.dumps(
                {
                    k: v
                    for k, v in inputs.items()
                    if k not in {"task_id", "poll_timeout", "poll_interval"}
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()
        task_id = inputs.get("task_id")
        saved = json.loads(job_path.read_text()) if job_path.exists() else None
        if saved:
            if saved.get("service") != service or (
                not task_id and saved.get("fingerprint") != fingerprint
            ):
                raise ValueError(
                    "Output belongs to another request; use a new output path"
                )
            task_id = task_id or saved.get("task_id")
            if not task_id:
                raise RainNexusError("submission_unknown_recover_task_id_before_retry")
            if (
                service == "avatar"
                and task_id == saved.get("task_id")
                and saved.get("output_sha256")
                and output.is_file()
                and hashlib.sha256(output.read_bytes()).hexdigest()
                == saved["output_sha256"]
            ):
                return {
                    "task_id": task_id,
                    "output_path": str(output),
                    "job_path": str(job_path),
                }
        if not task_id:
            save_job(
                job_path,
                {
                    "service": service,
                    "fingerprint": fingerprint,
                    "status": "submitting",
                },
            )
            task_id = submit()
            if not isinstance(task_id, str) or not task_id:
                raise RainNexusError("missing_task_id")
        save_job(
            job_path,
            {"service": service, "fingerprint": fingerprint, "task_id": task_id},
        )
        escaped = quote(task_id, safe="")
        paths = {
            "image": f"/api/v1/tasks/{escaped}",
            "seedance": f"/api/v3/contents/generations/tasks/{escaped}",
            "h3": f"/api/minimaxh3-video/v1/predictions/{escaped}/result",
            "avatar": f"/api/digital-human/tasks/{escaped}",
        }
        deadline = time.monotonic() + float(inputs.get("poll_timeout", 2700))
        interval = max(3, float(inputs.get("poll_interval", 3)))
        while time.monotonic() < deadline:
            task = self.request(paths[service], model=service == "seedance")
            status = task.get("status")
            if status in {"completed", "succeeded"}:
                if service == "image":
                    images = task.get("result", {}).get("images", [])
                    url = images[0].get("url") if len(images) == 1 else None
                elif service == "seedance":
                    url = task.get("content", {}).get("video_url")
                elif service == "h3":
                    urls = task.get("outputs", [])
                    url = urls[0] if len(urls) == 1 else None
                else:
                    # video_url can point to the authenticated API, not a signed CDN URL.
                    self.avatar_download(paths[service] + "/video", output)
                    # Some deployments delete the remote file after its first download.
                    save_job(
                        job_path,
                        {
                            "service": service,
                            "fingerprint": fingerprint,
                            "task_id": task_id,
                            "output_sha256": hashlib.sha256(
                                output.read_bytes()
                            ).hexdigest(),
                        },
                    )
                    return {
                        "task_id": task_id,
                        "output_path": str(output),
                        "job_path": str(job_path),
                    }
                if not isinstance(url, str) or not url:
                    raise RainNexusError("output_missing_or_expired_do_not_resubmit")
                download(url, output)  # Signed URL receives no Authorization header.
                return {
                    "task_id": task_id,
                    "output_path": str(output),
                    "job_path": str(job_path),
                    "usage": task.get("usage"),
                }
            if status not in {
                "queued",
                "running",
                "submitted",
                "in_progress",
                "created",
                "processing",
            }:
                raise RainNexusError("task_failed_or_unknown_status")
            time.sleep(interval)
        raise RainNexusError("poll_timeout_resume_existing_task")

    def avatar_download(self, path, output):
        # Digital-human downloads may redirect to COS. Never forward the bearer.
        response = requests.get(
            self.base + path,
            headers={"Authorization": "Bearer " + self.token()},
            allow_redirects=False,
            timeout=120,
        )
        if response.status_code == 302:
            download(response.headers.get("Location", ""), output)
        elif response.status_code == 200:
            write_bytes(output, response.content)
        else:
            raise RainNexusError("download_failed", response.status_code)


def credential(name):
    value = os.getenv(name, "")
    if not value:
        raise ValueError(f"Set {name}")
    return value


def write_bytes(path, data):
    path = Path(path)
    if not data:
        raise RainNexusError("empty_output")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".part")
    temp.write_bytes(data)
    temp.replace(path)


def upload(path, limit=512 * 1024 * 1024):
    path = Path(path)
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError("Input file missing, empty, or exceeds upload limit")
    return (
        path.name,
        path.read_bytes(),
        mimetypes.guess_type(path.name)[0] or "application/octet-stream",
    )


def media_url(path):
    if str(path).startswith(("https://", "asset://", "data:")):
        return str(path)
    _, raw, mime = upload(path, 30 * 1024 * 1024)
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


def schema(properties, required=(), *, recoverable=True):
    recovery = (
        {
            "task_id": {"type": "string", "minLength": 1},
            "poll_timeout": {"type": "number", "exclusiveMinimum": 0},
            "poll_interval": {"type": "number", "minimum": 3},
        }
        if recoverable
        else {}
    )
    return {
        "type": "object",
        "required": [*required, "output_path"],
        "properties": {
            **properties,
            "output_path": {"type": "string", "minLength": 1},
            "quoted_cost_usd": {
                "type": "number",
                "minimum": 0,
                "description": "User-confirmed account quote; an estimate, not actual billed usage.",
            },
            **recovery,
        },
        "additionalProperties": False,
    }


class RainNexusTool(BaseTool):
    provider = "rainnexus"
    runtime = ToolRuntime.API
    stability = ToolStability.BETA
    determinism = Determinism.STOCHASTIC
    dependencies: ClassVar[list] = ["python:requests"]
    resource_profile = ResourceProfile(network_required=True)
    resume_support = ResumeSupport.FROM_CHECKPOINT
    side_effects: ClassVar[list] = [
        "paid API call",
        "writes output and recovery sidecar",
    ]
    agent_skills: ClassVar[list] = ["rainnexus"]
    install_instructions = "Set RAINNEXUS_MODEL_API_KEY for images, H3, IndexTTS, text and Seedance. Other services use APP_TOKEN or APP_KEY + APP_SECRET."
    model_auth = False
    shared_auth = False

    def adapt_selector_inputs(self, inputs):
        data = dict(inputs)
        for key in (
            "preferred_tool",
            "preferred_provider",
            "hosting_provider",
            "allowed_providers",
            "task_context",
            "target_operation",
        ):
            data.pop(key, None)
        if data.get("operation") == "generate":
            data.pop("operation")
        return data

    @staticmethod
    def rename(data, source, target):
        if source in data:
            value = data.pop(source)
            if target in data and value != data[target]:
                raise ValueError(f"{source} and {target} disagree")
            data[target] = value

    def get_status(self):
        configured = (
            os.getenv("RAINNEXUS_MODEL_API_KEY")
            if self.model_auth
            else (
                os.getenv("RAINNEXUS_APP_TOKEN")
                or (
                    os.getenv("RAINNEXUS_APP_KEY") and os.getenv("RAINNEXUS_APP_SECRET")
                )
            )
        )
        if self.shared_auth and os.getenv("RAINNEXUS_MODEL_API_KEY"):
            configured = True
        return ToolStatus.AVAILABLE if configured else ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs):
        quote = inputs.get("quoted_cost_usd")
        if quote is not None:
            if (
                isinstance(quote, bool)
                or not isinstance(quote, (float, int))
                or not math.isfinite(quote)
                or quote < 0
            ):
                raise ValueError("quoted_cost_usd must be a finite nonnegative number")
            return float(quote)
        raise PriceQuoteRequired(
            "RainNexus account tariff required; usage is not USD cost"
        )

    def execute(self, inputs):
        try:
            import jsonschema

            jsonschema.validate(inputs, self.input_schema)
            result = self.run(inputs, Client())
            return ToolResult(
                success=True,
                data=result,
                artifacts=[inputs["output_path"]],
                cost_usd=None,
            )
        except Exception as exc:  # noqa: BLE001 - sanitize all exceptions at the tool boundary
            # Do not expose HTTP response bodies, credentials, signed URLs or input text.
            error = (
                str(exc)
                if isinstance(exc, RainNexusError)
                else f"RainNexus {type(exc).__name__}; validate inputs and configuration"
            )
            sidecar = str(inputs.get("output_path", "")) + ".rainnexus.json"
            return ToolResult(
                success=False, error=error, data={"job_path": sidecar}, cost_usd=None
            )

    @abstractmethod
    def run(self, inputs, client):
        raise NotImplementedError
