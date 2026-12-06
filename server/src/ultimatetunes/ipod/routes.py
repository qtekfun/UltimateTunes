# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`/ut/v1/ipod` (contracts/openapi/ut-v1.yaml). Stubs until T62 (devices, manifest, reports)
and T61 (derived copies) land: every operation answers `not_implemented`."""

from typing import Annotated, NoReturn

from fastapi import APIRouter, Path

from ultimatetunes.errors import FeatureNotImplemented

router = APIRouter(prefix="/ut/v1/ipod")

DeviceId = Annotated[str, Path(max_length=80)]


def _not_yet() -> NoReturn:
    raise FeatureNotImplemented()


@router.get("/devices")
async def list_devices() -> None:
    _not_yet()


@router.post("/devices")
async def register_device() -> None:
    _not_yet()


@router.put("/devices/{device_id}")
async def update_device(device_id: DeviceId) -> None:
    _not_yet()


@router.delete("/devices/{device_id}")
async def delete_device(device_id: DeviceId) -> None:
    _not_yet()


@router.get("/devices/{device_id}/manifest")
async def manifest(device_id: DeviceId) -> None:
    _not_yet()


@router.post("/devices/{device_id}/reports")
async def report_sync(device_id: DeviceId) -> None:
    _not_yet()


@router.get("/tracks/{track_id}/derived")
async def download_derived(track_id: DeviceId) -> None:
    _not_yet()
