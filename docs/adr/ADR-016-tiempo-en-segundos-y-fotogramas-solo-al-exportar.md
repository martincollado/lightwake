# ADR-016 — Tiempo en segundos y fotogramas solo al exportar

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: en el dominio, los tiempos son segundos (`NUMERIC(9,3)`). Los fotogramas solo aparecen en el paquete para Resolve, con los `fps` del proyecto (25 por defecto). Las horas de rodaje son `timestamptz`, y cada localización tiene su zona horaria IANA, que en España es `Europe/Madrid`.

**Por qué**: el script del sol suma una hora fija («CET, UTC+1»), y eso falla en horario de verano. Con `zoneinfo` no pasa.
