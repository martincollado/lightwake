# ADR-021 — Multilingüe desde el primer día

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**:

- **La interfaz**, todos los textos, va por catálogos, con español e inglés desde la fase 1. El idioma se elige por usuario y, si no, sale del navegador.
- **Los enumerados del dominio** (estados de realidad, tipos de plano, criterios) tienen traducción, no texto fijo.
- **La guía de rodaje** se exporta en el idioma del proyecto.
- **La IA** contesta en el idioma del usuario.
- **Las fechas, horas y números** van con el formato del idioma: «0,21 $» frente a «$0.21».

**Herramientas**: se elige al implementar, entre la i18n de Astro con Paraglide y i18next para las islas React. Lo que no se negocia es que no hay ni una cadena de interfaz escrita a mano en un componente.

**Por qué**: es open source y se hospedará para otros. Añadir el i18n después obliga a tocar cada pantalla.
