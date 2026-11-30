# SPDX-License-Identifier: AGPL-3.0-or-later
"""Invented corpus sources for the cine tests: written for these tests, no real project's data."""

from lightwake_domain.services.cine import SourceIn

GOLDEN = SourceIn(
    key="test:es:luz-de-tarde",
    kind="notes",
    title="Luz de tarde",
    author="Equipo de pruebas",
    license="CC0 1.0",
    license_url="https://creativecommons.org/publicdomain/zero/1.0/",
    url="https://example.org/luz-de-tarde",
    language="es",
    topics=["luz"],
    content="""La luz de tarde es la materia prima de muchos exteriores.

== Hora dorada ==
La hora dorada es el rato después del amanecer y antes de la puesta de sol en que la luz llega
rasante, cálida y suave. Las sombras son largas y la piel se ve favorecida.

Conviene llegar con el plano preparado: dura poco y cambia cada minuto.

== Hora azul ==
La hora azul llega cuando el sol ya está bajo el horizonte. El cielo se vuelve azul profundo y las
luces de la ciudad se equilibran con él durante unos minutos.

== Referencias ==
Lista de libros que no deben indexarse.
""",
)

LENSES = SourceIn(
    key="test:en:lenses",
    kind="notes",
    title="Choosing a focal length",
    author="Test team",
    license="CC BY-SA 4.0",
    license_url="https://creativecommons.org/licenses/by-sa/4.0/",
    url="https://example.org/lenses?oldid=1",
    language="en",
    topics=["lenses"],
    content="""## Portraits
A short telephoto between 85 and 135 millimetres flattens the face and separates the subject
from a soft background. Wide angles close to the face distort the nose.

## Landscapes
Wide angle lenses exaggerate depth and suit landscapes and tight interiors.
""",
)

AXIS = SourceIn(
    key="test:es:eje",
    kind="notes",
    title="El eje de acción",
    license="CC BY-SA 4.0",
    url="https://example.org/eje",
    language="es",
    topics=["continuidad"],
    content="""== Regla de los 180 grados ==
Entre dos personajes que conversan se traza una línea imaginaria, el eje. Si la cámara la cruza,
las miradas se invierten y el espectador se desorienta. El raccord de mirada depende de respetarla.
""",
)

ALL = (GOLDEN, LENSES, AXIS)
