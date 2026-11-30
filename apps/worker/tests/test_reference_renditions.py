# SPDX-License-Identifier: AGPL-3.0-or-later
"""A saved reference gets its renditions from the worker, with the real codecs (ADR-028)."""

import pyvips
from sqlalchemy import select

from lightwake_domain.ai.transport import HttpRequest, HttpResponse
from lightwake_domain.persistence.models import Asset, AssetDerivative, Job
from lightwake_domain.references import service
from lightwake_domain.services import derivatives as svc
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.runner import process_one

PAGE = {
    "query": {
        "pages": {
            "9": {
                "title": "File:Golden_hour.jpg",
                "imageinfo": [
                    {
                        "thumburl": "https://upload.wikimedia.org/thumb/9/1600px-Golden.jpg",
                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Golden_hour.jpg",
                        "width": 4000,
                        "height": 2250,
                        "extmetadata": {"LicenseShortName": {"value": "CC BY-SA 4.0"}},
                    }
                ],
            }
        }
    }
}


def _jpeg(width: int = 1920, height: int = 1080) -> bytes:
    """Photo-like content: smooth gradients plus noise, so the encoders have real work to do."""
    xyz = pyvips.Image.xyz(width, height)
    base = (xyz[0] * 255 / width).bandjoin([xyz[1] * 255 / height, (xyz[0] + xyz[1]) % 255])
    noise = pyvips.Image.gaussnoise(width, height, sigma=12, mean=0).bandjoin([0, 0])
    img = (base + noise).cast("uchar").copy(interpretation="srgb")
    return img.jpegsave_buffer(Q=90)


class _Net:
    def __init__(self, image: bytes) -> None:
        self.image = image

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        if "commons.wikimedia.org/w/api.php" in request.url:
            return HttpResponse.of_json(PAGE)
        assert request.url.startswith("https://upload.wikimedia.org/")
        return HttpResponse(200, self.image)


async def _drain(owner_factory, app_factory, storage, make_http):
    async with make_http(lambda r: None) as http:
        while await process_one(owner_factory, app_factory, storage, http, HANDLERS):
            pass


async def test_saving_a_wikimedia_reference_queues_and_makes_narrow_renditions(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    jpeg = _jpeg()
    async with scope(owner) as s:
        out = await service.save_result(
            s, owner, storage, _Net(jpeg), provider="wikimedia", result_id="File:Golden_hour.jpg",
            network_enabled=True,
        )  # fmt: skip
        original = out.asset
    async with scope(owner) as s:
        job = (await s.execute(select(Job).where(Job.kind == svc.JOB_KIND))).scalar_one()
        assert job.payload == {"asset_id": str(original.id)} and job.status == "pending"

    await _drain(owner_factory, app_factory, storage, make_http)

    async with scope(owner) as s:
        assert await storage.get(original.key) == jpeg  # the original is kept as fetched
        rows = (await s.execute(select(AssetDerivative))).scalars().all()
        widths = {}
        for r in rows:
            a = await s.get(Asset, r.asset_id)
            widths[r.profile] = (a.width, a.bytes)
        assert widths["img.avif.w320"][0] == 320 and widths["img.avif.w640"][0] == 640
        assert widths["img.avif.w640"][1] < len(jpeg) / 4  # far lighter than the 1920 original
        # ?w=640 resolves to the 640 AVIF, ?w=300 to the 320 one, ?w=700 to the 1280 one
        for want, w in (("w640", 640), ("w320", 300), ("w1280", 700)):
            chosen = await svc.choose(s, original.id, "image/avif,image/webp,*/*", w)
            assert chosen is not None and chosen.width == int(want[1:])
