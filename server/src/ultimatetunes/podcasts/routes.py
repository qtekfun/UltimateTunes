# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`/ut/v1/podcasts` (contracts/openapi/ut-v1.yaml). Shows are in `show_routes`; the rest
are in `progress_routes` (T44) or stubs until PLAN T43."""

from fastapi import APIRouter

from ultimatetunes.errors import FeatureNotImplemented
from ultimatetunes.podcasts import progress_routes, show_routes

router = APIRouter(prefix="/ut/v1/podcasts")
router.include_router(show_routes.router)  # T42
router.include_router(progress_routes.router)  # T44


def _stub() -> None:
    raise FeatureNotImplemented()


for _method, _path in (("POST", "/episodes/{episode_id}/request"),):
    router.add_api_route(_path, _stub, methods=[_method])
