# ADR-037 — Fuente de mareas: tablas de predicción del IHM

- **Estado**: propuesto (24 nov 2026)
- **Fecha**: 2026-11-24
- **Relacionado**: README §4.2, ADR-016 (zonas horarias), migración 0037

## Contexto y problema

`tides` (herramienta MCP, plan del día y guía) respondía siempre «compruébalo» porque no había proveedor. El dueño rueda en la costa y varios planos dependen de la marea. Hace falta una fuente gratuita, sin clave, con una base oficial defendible, y sin inventar datos: sin fuente o sin red debe seguir el «compruébalo».

## Opciones investigadas

1. **Instituto Hidrográfico de la Marina (IHM), servicio `getmarea`**: predicciones oficiales de las tablas de marea de 70 puertos de España, JSON/XML/TXT, sin clave. <https://ideihm.covam.es/api-ihm/getmarea?request=getlist&format=json> (puertos) y `...?request=gettide&id=3&format=json&date=20261125` (el corto de referencia = id 3; pleamares y bajamares con hora y altura de un día). Comprobado a mano el 24 nov 2026: responde para el corto de referencia, Llanes, Bilbao y Avilés; hay tablas de 2025 a 2027, y fuera de rango responde 200 con el texto «No existen datos para esa fecha».
2. **Open-Meteo Marine** (`sea_level_height_msl`, modelo SMOC de Météo-France a 0,08°, horario, 10 días, gratis para uso no comercial): <https://open-meteo.com/en/docs/marine-weather-api>. Su propia documentación dice que la precisión en costa es limitada y que no sirve para navegación ni sustituye al almanaque náutico. Es un modelo, no una tabla oficial; la altura es sobre el nivel medio global, no sobre el cero de las tablas. Se usó solo para contrastar (abajo).
3. **Puertos del Estado**: las URL que se probaron (`puertos.es`, `opendap.puertos.es`) solo devolvieron redirecciones; no se encontró una API de predicción abierta y sencilla. No verificado: puede existir un servicio que no se localizó.
4. **NOAA**: solo EE. UU.; descartada.

## Decisión

Se usa el **IHM** (opción 1): es la única con predicción oficial por puerto, gratuita, sin clave y con cobertura de toda España. Se implementa un solo proveedor (`ihm`). Open-Meteo Marine no se implementa.

- Un sitio usa el puerto de `Location.tide_station` (id, código o nombre; si no existe en la lista, no se adivina otro) o el más cercano a 25 km o menos; más lejos no hay cifra.
- El servicio solo da un día por llamada: se cachea por puerto y día UTC en `tide_cache` (UNLOGGED, migración 0037: recalculable con una llamada; sin `workspace_id` ni RLS porque no es dato del espacio) durante 30 días, más la lista de puertos.
- Las horas se tratan como instantes UTC y se pasan a la zona IANA del sitio con `zoneinfo`. El día local abarca dos días UTC y mide 23, 24 o 25 horas.
- La altura a la hora prevista de un plano (subiendo o bajando) se interpola con un coseno entre las dos marcas vecinas y se marca como aproximada. Si no hay marcas a ambos lados, o están a más de 9 h, no hay cifra.
- `TIDES_NETWORK_ENABLED` (por defecto `false`), `TIDES_BASE_URL` y `TIDES_USER_AGENT`. El ajuste del espacio `tides.provider` vacío = la fuente de la instancia, `ihm` = la misma explícita, otro valor = mareas apagadas («compruébalo»).
- Cada respuesta dice que es una predicción de tabla, de qué puerto y la atribución «© Instituto Hidrográfico de la Marina». La guía y el MCP solo leen la caché; la API rellena al montar el plan del día y el trabajo `refresh_weather` calienta las fechas de rodaje.

## Contraste hecho

La base horaria de la API no figura en lo que se leyó. Se contrastó contra Open-Meteo Marine en un puerto de prueba el 25 nov 2026: el IHM da pleamar a las 03:19, 15:47 y bajamar a las 09:32 y 21:47; el modelo, extremos horarios a las 03:00, 09:00, 15:00 y 21:00 UTC. Coincide con UTC (con hora local CET, +1, habría un desfase de una hora). Además, la serie de las 24 a 26 de octubre (cambio de hora el 25) no tiene saltos, lo que cuadra con UTC.

## No verificado

- **La base horaria UTC**: se infiere del contraste anterior y de que las tablas del IHM se publican en tiempo universal, pero la documentación de la API que se leyó no lo dice. Si fuera hora local, todas las horas saldrían corridas 1 o 2 h.
- **El cero de las alturas**: se asume el cero de la tabla del puerto (no el nivel medio del mar); la API no lo declara.
- **Condiciones de uso y licencia**: el servicio devuelve «© Instituto Hidrográfico de la Marina» y está enlazado desde su IDE (infraestructura de datos espaciales), pero no se leyó la licencia concreta de este servicio ni si permite uso personal automático. Se envía un `User-Agent` propio y se cachea 30 días para no insistir.
- **Disponibilidad**: no hay SLA; se vio un 500 al llamar sin `request`. Un fallo es «no disponible», nunca una excepción.
- **Cobertura fuera de los puertos probados y de 2027**: solo se probaron cuatro puertos y las fechas citadas; el mismo servicio tiene 70 puertos, no comprobados uno a uno.
- **Comparación con una tabla impresa**: no se hizo; falta que el dueño compruebe una pleamar real.

## Consecuencias

- **A favor**: cifras oficiales y gratuitas para España, sin claves ni dependencias nuevas; el «compruébalo» sigue siendo la respuesta sin dato; la guía, el MCP y el plan del día comparten el mismo servicio.
- **En contra**: una llamada por puerto y día (hasta 33 por rango); una caída del servicio apaga las cifras no cacheadas; las alturas son de tabla, no del mar del momento.
