# ADR-027 — Motor de sol propio, con astral como oráculo de tests

- **Estado**: aceptado (22 nov 2026; Martin delegó la elección)
- **Fecha**: 2026-11-22
- **Sustituye a**: —
- **Relacionado**: ADR-016, ADR-020, ADR-023

## Contexto y problema

El motor del sol (`lightwake_domain/sun.py`, README §4.1) nació como el script de un corto personal y sus tests dorados usaban solo Londres. Martin decidió que debe valer en cualquier punto del mundo y no depender de aquel guion. Había fallos reales:

1. **Polos**: sin salida o puesta (sol de medianoche, noche polar) devolvía `None` sin decir por qué.
2. **Horario de verano**: recorría el día sumando minutos a una hora local (`datetime + timedelta` con `zoneinfo` suma reloj de pared), así que en los días de cambio de hora (23 o 25 h) contaba mal; con medianoche inexistente (Santiago) también.
3. La salida y la puesta se definían como «elevación aparente > 0», unos 0,27° y casi 2 min más tarde que la definición estándar (centro del sol a −0,833° del horizonte geométrico).

## Alternativas estudiadas (consultado en PyPI el 2026-11-22)

| Librería | Licencia | Mantenimiento | Dependencias | Notas |
| --- | --- | --- | --- | --- |
| **astral** 3.2 | Apache-2.0 | última versión nov 2022, estable | ninguna (Python puro) | amanecer, ocaso, mediodía, azimut, elevación, `time_at_elevation`; en polos lanza `ValueError`; su hora dorada/azul (−4° a 6° y −8° a −4°) no coincide con la nuestra |
| skyfield 1.55 | MIT | activo (ago 2026) | numpy, jplephem, sgp4, certifi | **necesita efemérides (`de421.bsp`, unos 17 MB) que descarga de la red**: inaceptable en una instancia autohospedada salvo que se empaqueten; precisión de sobra y peso excesivo |
| pvlib 0.16.1 | BSD-3 | activo (sep 2026) | numpy, pandas, scipy, h5py, requests… | pensada para energía solar; muy pesada para una función pura |
| pysolar 0.13 | **GPL-3** | ene 2025 | numpy | solo posición, sin salida y puesta propias; GPL-3 es compatible con AGPL-3 pero añade carga de licencia a quien reutilice el dominio |
| suntime 1.4 | LGPL-3 | ago 2026 | dateutil | solo salida y puesta, sin posición |

Ninguna calcula las ventanas con nuestros umbrales configurables ni el «sol a la espalda de la cámara», así que habría que escribir esa capa encima igualmente. De soporte de Python 3.15: solo se ha probado astral (es Python puro y es lo que usan los tests); del resto no se ha verificado.

## Decisión

**(b) Se mantiene el motor propio, puro y sin dependencias, y `astral` entra solo como dependencia de desarrollo (grupo `dev`, `astral>=3.2,<4`) y oráculo de los tests.**

Motivos: el motor es corto y ya hace lo que la aplicación necesita (ventanas con umbrales por instancia, azimut para la cámara); una dependencia de ejecución no quitaría esa capa y añadiría superficie, y las opciones más precisas (skyfield, pvlib) son pesadas o necesitan red. astral es Apache-2.0, no trae dependencias y es un oráculo independiente (el algoritmo de NOAA), así que un fallo común es improbable. Que no publique versiones desde 2022 no importa en un oráculo de tests.

Cambios en el motor, con las firmas públicas intactas (`position`, `solar_day`, `sun_behind_camera`, `Thresholds`, `Window`):

- Salida y puesta con la definición estándar (−0,833° geométrico), interpoladas al segundo.
- El día local se recorre en instantes UTC entre las dos medianoches locales (23, 24 o 25 h).
- `SolarDay.state` nuevo: `normal`, `midnight_sun` o `polar_night`. En los dos últimos, `sunrise`, `sunset` y sus azimuts son `None`. Un día con un solo cruce (cerca del círculo polar) es `normal` con el otro en `None`; nunca se inventa una hora.
- `state` sale en `GET /v1/sun`, en `GET .../locations/{id}/sun` y en la herramienta MCP del sol. La web (E11) lo explica con textos es/en («Sol de medianoche», «Noche polar»); el resto de pantallas ya trataban salida y puesta nulas.

## Consecuencias

- Medido contra astral en 12 lugares y 4 fechas: salida y puesta dentro de ±1 min, elevación ±0,15° y azimut ±0,5° (por encima de 85° de elevación el azimut no se compara).
- Los tests dorados nuevos (`test_sun_worldwide.py`) cubren ecuador, latitudes medias, hemisferio sur, polos en los solsticios, cambios de hora en Europa, Australia, Chile y Nueva Zelanda, y la línea de fecha (Kiritimati, Pago Pago).
- Límite conocido: el algoritmo de baja precisión se degrada hacia los polos; el día exacto de entrada al sol de medianoche puede variar un día o dos respecto a una efeméride.
- Pendiente: con `polar_night`, el plan del día sigue recurriendo a «todo el día» cuando el plano no declara luz (`weather.py`); se puede afinar más adelante.
