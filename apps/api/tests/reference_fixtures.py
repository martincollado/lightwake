# SPDX-License-Identifier: AGPL-3.0-or-later
"""Provider answers written by hand (shape from each provider's docs). No test hits the network."""

from lightwake_domain.ai.transport import HttpRequest, HttpResponse

PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"2" * 64

WIKIMEDIA_SEARCH = {
    "continue": {"gsroffset": 20, "continue": "gsroffset||"},
    "query": {
        "pages": {
            "9": {
                "title": "File:Golden_hour_over_the_bay.jpg",
                "index": 1,
                "imageinfo": [
                    {
                        "thumburl": "https://upload.wikimedia.org/thumb/9/640px-Golden.jpg",
                        "url": "https://upload.wikimedia.org/9/Golden.jpg",
                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Golden_hour_over_the_bay.jpg",
                        "width": 4000,
                        "height": 2000,
                        "extmetadata": {
                            "LicenseShortName": {"value": "CC BY-SA 4.0"},
                            "LicenseUrl": {
                                "value": "https://creativecommons.org/licenses/by-sa/4.0"
                            },
                            "Artist": {"value": '<a href="//x">Luis &amp; Co</a>'},
                        },
                    }
                ],
            },
            "7": {
                "title": "File:Tall_tower.png",
                "index": 2,
                "imageinfo": [
                    {
                        "thumburl": "https://upload.wikimedia.org/thumb/7/640px-Tall.png",
                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Tall_tower.png",
                        "width": 1000,
                        "height": 3000,
                        "extmetadata": {"LicenseShortName": {"value": "Public domain"}},
                    }
                ],
            },
        }
    },
}
WIKIMEDIA_GET = {
    "query": {
        "pages": {
            "9": {
                "title": "File:Golden_hour_over_the_bay.jpg",
                "imageinfo": [
                    {
                        "thumburl": "https://upload.wikimedia.org/thumb/9/1600px-Golden.jpg",
                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Golden_hour_over_the_bay.jpg",
                        "width": 4000,
                        "height": 2000,
                        "extmetadata": {
                            "LicenseShortName": {"value": "CC BY-SA 4.0"},
                            "Artist": {"value": "Luis"},
                        },
                    }
                ],
            }
        }
    }
}

PEXELS_PHOTO = {
    "id": 555,
    "width": 4000,
    "height": 6000,
    "url": "https://www.pexels.com/photo/street-555/",
    "photographer": "Mia Torres",
    "photographer_url": "https://www.pexels.com/@mia",
    "avg_color": "#3A4B5C",
    "alt": "Wet street at night",
    "src": {
        "large2x": "https://images.pexels.com/photos/555/large2x.jpg",
        "large": "https://images.pexels.com/photos/555/large.jpg",
        "medium": "https://images.pexels.com/photos/555/medium.jpg",
    },
}
PEXELS_SEARCH = {"page": 1, "per_page": 20, "total_results": 1, "photos": [PEXELS_PHOTO]}

UNSPLASH_PHOTO = {
    "id": "us1",
    "width": 5000,
    "height": 3000,
    "color": "#112233",
    "description": "Fog over pines",
    "urls": {
        "regular": "https://images.unsplash.com/photo-us1?w=1080",
        "small": "https://images.unsplash.com/photo-us1?w=400",
    },
    "links": {
        "html": "https://unsplash.com/photos/us1",
        "download_location": "https://api.unsplash.com/photos/us1/download?ixid=abc",
    },
    "user": {"name": "Kai Berg", "links": {"html": "https://unsplash.com/@kai"}},
}
UNSPLASH_SEARCH = {"total": 1, "total_pages": 1, "results": [UNSPLASH_PHOTO]}


class FakeNet:
    """Maps URL prefixes (longest wins) to answers and records every request. Unknown URLs fail the test."""

    def __init__(self) -> None:
        self.routes: dict[str, HttpResponse] = {}
        self.requests: list[HttpRequest] = []

    def on(self, prefix: str, response: HttpResponse) -> None:
        self.routes[prefix] = response

    def json(self, prefix: str, data: object, status: int = 200) -> None:
        self.on(prefix, HttpResponse.of_json(data, status))

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        for prefix in sorted(self.routes, key=len, reverse=True):
            if request.url.startswith(prefix):
                return self.routes[prefix]
        raise AssertionError(f"unexpected request {request.url}")
