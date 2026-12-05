import base64
import csv
import io
import time
from typing import Literal

from PIL import Image
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    duration_ms: int = Field(350, ge=50, le=4000)
    fail_until: int = Field(0, ge=0, le=5)
    size: int = Field(128, ge=32, le=256)
    rows: int = Field(50, ge=1, le=500)


class JobSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["simulate", "image", "report"]
    payload: Payload = Field(default_factory=Payload)
    run_at: AwareDatetime | None = None
    max_attempts: int = Field(3, ge=1, le=5)

    @model_validator(mode="after")
    def bounded_schedule(self):
        from datetime import datetime, timedelta, timezone

        if self.run_at and self.run_at > datetime.now(timezone.utc) + timedelta(hours=24):
            raise ValueError("Jobs may be scheduled up to 24 hours in advance")
        return self


def retry_delay(attempt):
    return min(30, 2 ** (attempt - 1))


def run(kind, payload, attempt):
    if kind == "simulate":
        time.sleep(payload["duration_ms"] / 1000)
        if attempt <= payload["fail_until"]:
            raise ValueError("Simulated handler failure")
        return {"duration_ms": payload["duration_ms"]}
    if kind == "image":
        size = payload["size"]
        source = Image.linear_gradient("L").convert("RGB").resize((size * 2, size * 2))
        thumb = source.resize((size, size), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        thumb.save(buffer, format="PNG")
        return {"width": size, "height": size,
                "png_base64": base64.b64encode(buffer.getvalue()).decode()}
    if kind == "report":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["row", "units"])
        writer.writerows((row, row * 3) for row in range(1, payload["rows"] + 1))
        return {"rows": payload["rows"], "csv": buffer.getvalue()}
    raise ValueError("Unknown job type")
