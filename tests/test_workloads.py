import base64
import io
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image
from pydantic import ValidationError

from taskflow.workloads import JobSpec, retry_delay, run


def test_backoff_doubles_and_caps():
    assert [retry_delay(n) for n in range(1, 8)] == [1, 2, 4, 8, 16, 30, 30]


def test_image_is_valid_png_at_requested_size():
    result = run("image", {"size": 64}, 1)
    with Image.open(io.BytesIO(base64.b64decode(result["png_base64"]))) as image:
        assert image.format == "PNG"
        assert image.size == (64, 64)


def test_report_contains_header_and_all_rows():
    assert run("report", {"rows": 2}, 1)["csv"].splitlines() == ["row,units", "1,3", "2,6"]


def test_simulation_can_recover_on_retry():
    payload = {"duration_ms": 50, "fail_until": 1}
    with pytest.raises(ValueError, match="Simulated handler failure"):
        run("simulate", payload, 1)
    assert run("simulate", payload, 2) == {"duration_ms": 50}


@pytest.mark.parametrize("spec", [
    {"kind": "arbitrary"},
    {"kind": "simulate", "payload": {"duration_ms": 4001}},
    {"kind": "image", "payload": {"url": "https://example.com/image"}},
    {"kind": "report", "payload": {"rows": 501}},
    {"kind": "simulate", "run_at": "2026-01-01T12:00:00"},
    {"kind": "simulate", "run_at": datetime.now(timezone.utc) + timedelta(hours=25)},
])
def test_unbounded_or_invalid_inputs_are_rejected(spec):
    with pytest.raises(ValidationError):
        JobSpec.model_validate(spec)
