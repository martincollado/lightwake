// SPDX-License-Identifier: AGPL-3.0-or-later
// Plantillas, primera vez, primeros pasos y estados vacíos (DESIGN.md §6j, E93 y M93). El inglés
// (onboarding.en.ts) se tipa desde esta forma, así que una clave que falte rompe la compilación.
export const onboardingEs = {
  welcome: {
    greeting: 'Hola, {name}',
    greetingAnon: 'Hola',
    title: 'Prepara tu primer rodaje',
    lead: 'Lightwake ordena lo que pasa antes de encender la cámara: la idea, los planos con su sitio y su luz, el sonido y la guía para el móvil. Elige cómo empezar; nada es definitivo.',
    paths: {
      template: {
        eyebrow: 'Recomendado',
        title: 'Con una plantilla',
        body: 'Corto, documental, pieza de marca, viaje, videoclip o foto. Trae partes, planos de ejemplo y listas.',
        action: 'Ver plantillas',
      },
      example: {
        eyebrow: 'Sin riesgo',
        title: 'Explora un ejemplo',
        body: '«Marea baja», un corto inventado de 2 min con 2 partes, 5 planos, sitios y guía. Tócalo todo: se puede restaurar.',
        action: 'Abrir el ejemplo',
        opening: 'Abriendo…',
      },
      assistant: {
        eyebrow: 'Con IA',
        title: 'Cuéntaselo al asistente',
        body: 'Escribe la idea en una frase y el asistente propone el brief, las partes y los planos. Tú aceptas lo que quieras.',
        action: 'Escribir la idea',
      },
    },
    wayTitle: 'El camino de un proyecto',
    way: {
      idea: { title: 'Idea', body: 'Brief y las tres preguntas' },
      shots: { title: 'Planos', body: 'Sitio, sol, marea y permiso' },
      sound: { title: 'Sonido', body: 'Voz, música y silencios' },
      shoot: { title: 'Rodaje', body: 'Guía y plan del día en el móvil' },
      edit: { title: 'Montaje', body: 'Animatic y conformado en Resolve' },
    },
    mcpHint:
      '¿Ya trabajas con Claude? Conecta el MCP en Cuenta → Conexiones MCP y pídele «crea el proyecto de mi corto»: aparecerá aquí.',
    failed: 'No se pudo crear el proyecto. Inténtalo de nuevo.',
  },
  gallery: {
    title: 'Nuevo proyecto',
    lead: 'Empieza con una plantilla: trae partes, planos de ejemplo, criterios y la lista «antes de salir». Todo se puede cambiar después.',
    filtersLabel: 'Tipo de plantilla',
    filterAll: 'Todas',
    filterVideo: 'Vídeo',
    filterPhoto: 'Foto',
    chosen: 'Elegida',
    metaVideo: 'Vídeo',
    metaPhoto: 'Foto',
    partsCount: { one: '{n} parte', other: '{n} partes' },
    shotsCount: { one: '{n} plano', other: '{n} planos' },
    takesCount: { one: '{n} toma', other: '{n} tomas' },
    structureLabel: 'Estructura de la plantilla',
    otherWayTitle: 'O empieza de otra forma',
    blank: { title: 'En blanco', body: 'Un proyecto vacío, sin partes ni planos.' },
    sentence: {
      title: 'Desde una frase',
      body: 'Cuéntaselo al asistente y te propone el tablero.',
    },
    import: { title: 'Importar', body: 'Un planos.json o el proyecto hecho por Claude.' },
    loadFailed: 'No se pudieron cargar las plantillas.',
    empty: 'Ninguna plantilla de este tipo.',
    previewTitle: '{name} · vista previa',
    previewDuration: 'Duración orientativa: {duration}',
    partLabel: 'Parte {n}',
    untitled: 'Proyecto nuevo',
    sentenceLabel: 'Tu idea en una frase',
    sentencePlaceholder: 'Un corto de 3 minutos sobre…',
    sentenceHint:
      'No se crea nada hasta que la envíes. El asistente propone el brief, las partes y los planos.',
    propose: 'Proponer tablero',
    bringsTitle: 'Qué trae',
    brings: {
      brief: 'Brief con las tres preguntas del director',
      examples: '{shots} de ejemplo con tipo, objetivo y luz',
      criteria: 'Criterios de director para el asistente',
      checklists: 'Lista «antes de salir» y sonidos que grabar',
      canvas: 'Lienzo colocado por partes',
      voice: 'Textos de voz de ejemplo',
    },
    nameLabel: 'Nombre del proyecto',
    namePlaceholder: 'Faro de invierno',
    nameHint:
      'Los planos de ejemplo llevan «Ejemplo» hasta que los cambies; se borran de una vez desde Planos.',
    blankHint: 'Se crea vacío. Lo llenas a mano, con el asistente o importando.',
    cancel: 'Cancelar',
    create: 'Crear proyecto',
    creating: 'Creando…',
    failed: 'No se pudo crear el proyecto. Inténtalo de nuevo.',
    templates: {
      cortometraje: {
        name: 'Cortometraje',
        description: 'Ficción con arco: planteamiento, detonante, complicación, clímax y cierre.',
      },
      'documental-corto': {
        name: 'Documental corto',
        description: 'Retrato breve de una persona, un oficio o un lugar, con voz que acompaña.',
      },
      'pieza-de-marca': {
        name: 'Pieza de marca',
        description: 'Anuncio breve: gancho, producto en uso y cierre con llamada.',
      },
      'viaje-o-familia': {
        name: 'Viaje o familia',
        description: 'Un recuerdo en vídeo: salida, camino, destino y vuelta.',
      },
      videoclip: {
        name: 'Videoclip',
        description: 'Imagen al servicio de una canción: estrofas, estribillo y puente.',
      },
      'sesion-de-foto': {
        name: 'Sesión de foto',
        description: 'Retrato o producto: retratos, detalles y ambiente, con tomas por foto.',
      },
    } as Record<string, { name: string; description: string }>,
  },
  firstSteps: {
    title: 'Primeros pasos',
    summary: '{done} de {total} · unos 20 minutos para tener la guía de rodaje en el móvil',
    summaryShort: '{done} de {total}',
    progressLabel: 'Progreso de los primeros pasos',
    stepsLabel: 'Pasos',
    hide: 'Ocultar',
    hideLong: 'Ocultar los primeros pasos',
    stepWord: 'Paso {n}',
    state: { done: 'Hecho', current: 'Ahora', pending: 'Pendiente' },
    steps: {
      template: {
        title: 'Elegir plantilla',
        explain: 'Ya tienes la estructura del proyecto: partes, planos y listas.',
      },
      brief: {
        title: 'Escribir el brief',
        explain:
          'Cuenta de qué trata y qué cambia: el ángulo y los contrastes. Con eso el asistente y la cadena guiada saben qué proponerte.',
        action: 'Escribir el brief',
        assistant: 'Adaptar con el asistente',
      },
      shots: {
        title: 'Cambiar los planos de ejemplo',
        titleNone: 'Añadir tus planos',
        explain:
          'La plantilla ha puesto {n} planos marcados «Ejemplo». Cámbialos por los tuyos uno a uno, pídele al asistente que los adapte a tu brief, o bórralos todos y empieza desde tus partes.',
        explainNone:
          'Aún no hay planos. Añade el primero o deja que el asistente proponga una primera lista.',
        action: 'Ir a los planos',
        assistant: 'Adaptar con el asistente',
      },
      sites: {
        title: 'Poner los sitios',
        explain:
          'Pon dónde vas a rodar. Lightwake calcula la luz, el sol y la marea de cada plano; sin sitio no puede.',
        action: 'Ir a los sitios',
      },
      team: {
        title: 'Invitar colaboradores',
        explain:
          'Si no rodarás solo, invita a quien ayude. Es opcional: puedes hacerlo cuando quieras.',
        action: 'Invitar',
      },
      guide: {
        title: 'Exportar la guía',
        explain:
          'La guía de rodaje se lee en el móvil, sin cobertura. Expórtala cuando los planos y los sitios estén listos.',
        action: 'Exportar la guía',
      },
    },
    detail: {
      done: 'Hecho',
      todo: 'Por hacer',
      examples: '{n} por revisar',
      noShots: 'Sin planos',
      sites: { one: '{n} sitio', other: '{n} sitios' },
      template: 'Elegida',
      siteHint: 'Mapa, sol y marea',
      teamHint: 'Opcional',
      guideHint: 'Al móvil',
      briefHint: 'Las tres preguntas',
    },
  },
  empty: {
    shots: {
      title: 'Aún no hay planos',
      body: 'Un plano es lo que vas a rodar: dónde, con qué luz y qué tiene que sentirse. Empieza por las partes del brief o deja que el asistente proponga una primera lista.',
      primary: 'Proponer planos',
      secondary: 'Añadir un plano',
    },
    sites: {
      title: 'Ningún sitio en el mapa',
      body: 'Pon dónde vas a rodar y Lightwake calcula la luz, el sol y la marea de cada plano. Sube una foto del lugar y sitúala con su GPS.',
      primary: 'Añadir un sitio',
      secondary: 'Subir fotos de scouting',
    },
    sound: {
      title: 'El sonido va antes que la imagen',
      body: 'Coloca la voz en off y elige la música sobre la línea de tiempo antes de rodar: así sabes cuánto dura cada parte y qué planos faltan.',
      primary: 'Escribir la voz',
      secondary: 'Elegir música',
    },
  },
  examples: {
    pill: 'Ejemplo',
    banner:
      '{n} de {total} planos siguen siendo de ejemplo. Cámbialos o bórralos cuando quieras; no salen en la guía ni en el dosier.',
    deleteAll: 'Borrar los {n}',
    confirmTitle: 'Borrar los {n} planos de ejemplo',
    confirmBody:
      'Se borran solo los planos que siguen marcados como ejemplo, con sus viñetas, su equipo y sus vínculos. Los planos que ya has cambiado se quedan. Los siguientes se renumeran.',
    deleting: 'Borrando…',
    failed: 'No se pudieron borrar los planos de ejemplo.',
  },
};
