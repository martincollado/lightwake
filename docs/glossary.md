# Glossary — domain terms (Spanish spec ↔ English code)

The master spec (`README.md`) is written in Spanish. Code, API, MCP tools and commits are in English.
This table is the single mapping. New domain terms are added here first.

| Spec (es) | Code (en) | Notes |
|---|---|---|
| Espacio | `Workspace` / `workspaces` | ADR-002. Every domain table has `workspace_id`. |
| Usuario / Miembro / Rol | `User`, `Member`, `Role` (`owner`, `editor`, `viewer`, `client`) | |
| Invitación | `Invitation` | |
| Proyecto | `Project` | `kind`: `video` \| `photo`; `privacy`: `public` \| `private` |
| La idea en una frase / contrastes | `angle`, `contrasts` | The central theme (spec §0, method) |
| Documento | `Document` | `kind`: `vision`, `visual_bible`, `candidate_texts`, `voice_script`, `rhythm_map`, `source`, `note` |
| Parte (escena) | `Part` | `order` → code `"1"` |
| Plano | `Shot` | code `"1.1"` derived from part + order (ADR-014) |
| Qué se ve | `what` | |
| Texto / se dice | `text`, `spoken` | |
| Grupo (lugar) | `group` | The guide's "where are you" filter |
| Sitio | `site` | Free-text site detail |
| Cámara / altura / luz / sonido / cuándo | `camera`, `height`, `light`, `sound`, `when` | |
| Ventana de rodaje | `ShootingWindow` | Structured `when` |
| Realidad | `Reality` | `status`: `safe`, `permit`, `to_check`, `changed` |
| Por qué | `why` | |
| Prompt de viñeta | `frame_prompt` | |
| Estado de rodaje | `shoot_status`: `pending`, `shot`, `discarded` | |
| Imprescindible | `essential` | El plano sin el cual la historia se rompe. Antes «esencial». La guía y el plan del día lo ponen primero; el resto es «Si da tiempo» |
| Brief | `ProjectBrief` (`project_briefs`) | Lo que pidieron, en campos; uno por proyecto. `self_initiated` = encargo propio, sin cliente |
| Entregable | brief `deliverables` | `name`, `format`, `duration_s`, `orientation` |
| Ordenar con el asistente | `organize` (`assistant/brief.py`) | Propone valores por campo a partir del texto pegado; no escribe hasta que se acepta |
| Tamaño de plano / movimiento / desde | `shot_size`, `movement`, `rig` | Vocabularies from Aerset storyboard.py |
| Localización | `Location` | |
| Mis sitios (sitio de la biblioteca) | `Place` / `places` | ADR-057: private to one member; a location is a copy (`Location.place_id`). Not the shot's free-text `site` |
| Interior / exterior | `setting` | `interior` \| `exterior`; NULL on a location = not said |
| Plano–localización | `ShotLocation` (`role`: `primary` \| `alternative`) | |
| Permiso | `Permit` (`kind`: `place`, `drone`, `image_rights`, `other`; `status`: `not_requested`, `requested`, `granted`, `denied`, `not_needed`) | |
| Persona | `Person` (`role`: `character`, `contact`, `guide`, `crew`, `client`) | |
| Referencia (biblioteca) | `Reference` | Workspace-level library |
| Asset | `Asset` (`kind`, `storage`: `object` \| `local_path`) | |
| Viñeta | `Frame` (versioned, one active) | "frame" = storyboard frame |
| Bloque de voz / toma | `VoiceBlock`, `VoiceTake` | code `"V1"`. A `VoiceTake` is one attempt (toma); it hangs from a `VoiceCue`, or from the block when it covers it whole (ADR-029) |
| Take (doblaje, pautado) | `VoiceCue` / `voice_cues` | The recording unit of the Spanish dubbing script: a slice of a block's text with TCR in/out, speaker and the director's indication. Code `"V7.2"` derived from block + order. Not `take`, which would collide with `VoiceTake` and `ShotTake` |
| Pautado / pautar | `cue split` | Cutting a block into takes |
| Dirección de voz / visión | voice direction; `Document.kind = voice_direction` | A function of editors, not a role. In the UI, «Dirección de voz», to keep it apart from the assistant's «Director» |
| Pedir otra toma | `retake_request` | |
| Cue de sonido | `SoundCue` (`kind`: `effect`, `ambience`, `room_tone`) | |
| Pieza musical / segmento | `MusicPiece`, `MusicSegment` | |
| Ajustes de mezcla | `MixSettings` | |
| Tramo de mezcla | `MixSpan` (`kind`: `no_music`, `real_sound_only`, `silence`) | |
| Marcador | `Marker` | |
| Uso de stock | `StockUse` | |
| Ítem de lista | `ChecklistItem` (`list`: `before_leaving`, `sounds`, `permits`) | |
| Generación | `Generation` (`status`: `budgeted`, `approved`, `running`, `completed`, `failed`, `discarded`) | ADR-013 |
| Lienzo / nodo / arista | `Canvas`, `CanvasNode`, `CanvasEdge` | ADR-008 |
| Propuesta de la IA | `Proposal` (`status`: `pending`, `accepted`, `partial`, `discarded`) | ADR-019 |
| Criterio de director | `DirectorCriterion` | |
| Instantánea | `Snapshot` | |
| Exportación | `Export` | |
| Trabajo (cola) | `Job` | PG queue (ADR-004) |
| Guía de rodaje | `ShootingGuide` | |
| Sol / día solar | `sun.position()`, `SolarDay` | |
| Material / equipo (pieza) | `GearItem` (`category`: `camera`, `lens`, `drone`, `battery`, `card`, `microphone`, `recorder`, `tripod`, `gimbal`, `light`, `filter`, `accessory`; `status`: `ready`, `needs_attention`, `in_repair`, `lost`, `retired`) | ADR-031 |
| Kit / maleta | `GearKit` | se expande al asignarse |
| Equipo del plano | `ShotGear` | |
| Mantenimiento | `GearMaintenance` | |
| Papeles del dron | `GearDocument` (`operator_registration`, `pilot_a1_a3`, `pilot_a2`, `insurance`, `other`) | |
| Clase del dron (C0–C6) | `DroneClass` | EASA, Reg. (UE) 2019/945 |
| Régimen (A1, A2, A3) | `gear.open_category()` | calculado, no se guarda |
| Ficha de modelo (catálogo de la instancia) | `GearModel` (`status`: `proposed`, `accepted`, `rejected`; `origin`: `ai_search`, `mcp`, `manual`) | ADR-031 §6 bis |
| Búsqueda de ficha con IA | `Generation` con `kind` `gear_specs` y el trabajo `enrich_gear` | presupuesto y aprobación (ADR-013) |
