// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing pública (ADR-050): se sirve en el host de `LANDING_HOST`. El ejemplo «Marea baja» es
// inventado; sus horas de sol salen del motor y la marea no tiene fuente, así que se dice.
// Aquí no hay ni un precio: los planes y sus cifras llegan del servicio Cloud, si lo hay.
export const landingEs = {
  metaTitle: 'Lightwake · Prepara tu rodaje con el sitio, el sol y la marea de verdad',
  metaDescription:
    'Lightwake prepara rodajes de vídeo y de foto: cada plano con su sitio real, su sol, su marea y su permiso; viñetas, voz, música, la guía en el móvil y el animatic. Código abierto.',
  skipContent: 'Saltar al contenido',
  skipPricing: 'Ir a precios',
  nav: {
    label: 'Principal',
    how: 'Cómo funciona',
    reality: 'Realidad',
    claude: 'Claude y MCP',
    pricing: 'Precios',
    openSource: 'Código abierto',
    signIn: 'Entrar',
    waitlist: 'Lista de espera',
    language: 'Idioma',
    /** Cada idioma en su propio nombre; el código corto es lo que se ve. */
    languages: { es: 'Español', en: 'English' },
  },
  rail: {
    label: 'Capítulos',
    hint: '← → capítulos',
    /** Nombre corto de cada momento, en orden (00–08). */
    chapters: [
      'Inicio',
      'Guion y planos',
      'Sitios reales',
      'Viñetas',
      'Voz y sonido',
      'Guía y animatic',
      'Claude y MCP',
      'Precios',
      'Empezar',
    ],
    chaptersNoCloud: [
      'Inicio',
      'Guion y planos',
      'Sitios reales',
      'Viñetas',
      'Voz y sonido',
      'Guía y animatic',
      'Claude y MCP',
      'Código abierto',
      'Empezar',
    ],
  },
  hero: {
    kicker: 'Ejemplo · «Marea baja» · Villaverde de Mar · 21 jun · 05:58',
    title: 'Llega al rodaje sabiendo dónde, cuándo y con qué luz.',
    lead: 'Cada plano con su sitio real, su sol, su marea y su permiso; las viñetas, la voz y la guía en el móvil.',
    ctaWaitlist: 'Apuntarme a la lista de espera',
    ctaSignIn: 'Entrar',
    ctaHow: 'Ver cómo funciona',
  },
  /** «Cómo funciona · 01 / 05». */
  howKicker: 'Cómo funciona · {n} / {total}',
  steps: {
    script: {
      title: 'Guion y planos',
      body: 'Escribe la idea o pégala. Sale la lista de planos con partes, orden y duración.',
    },
    sites: {
      title: 'Sitios reales',
      body: 'Cada plano en su punto del mapa. El sol se calcula; la marea y el permiso se comprueban, y si nadie lo ha hecho, la ficha lo dice.',
    },
    frames: {
      title: 'Viñetas',
      body: 'Una imagen por plano, con versiones. Solo una está activa.',
    },
    sound: {
      title: 'Voz, música y sonido',
      body: 'Graba la voz en el navegador, coloca la música y apunta los sonidos.',
    },
    guide: {
      title: 'Guía y animatic',
      body: 'La guía del día en el móvil y el animatic listo para DaVinci Resolve.',
    },
  },
  sound: {
    /** El interruptor del menú. */
    label: 'Sonido',
    turnOn: 'Activar sonido',
    turnOff: 'Quitar sonido',
    mix: 'Mezcla del plano 1.1',
    now: 'Suena ahora · Plano 1.1',
    tracks: { voice: 'Voz', music: 'Música', ambience: 'Ambiente' },
    note: 'La música baja bajo la voz · Ambiente real del puerto',
    /** Mientras la mezcla no tiene voz. */
    noteBed: 'Música y ambiente real del puerto',
    listen: 'Escuchar el plano 1.1',
    stop: 'Parar',
  },
  claude: {
    kicker: 'Claude y MCP · La IA entra por la puerta',
    title: 'Claude piensa. Lightwake lo guarda y lo enseña.',
    body: 'Conecta Claude con el servidor MCP y trabaja hablando. Todo queda en filas de verdad, con su historial.',
    prompt: 'Prepara un corto de dos minutos sobre el puerto al amanecer. Dos partes, voz en off.',
    /** Lo que devuelve cada llamada del ejemplo, en el orden de `create_project`, `upsert_shots`, `upsert_locations`, `view_chain`. */
    results: [
      '«Marea baja»',
      '5 planos · idempotente',
      '4 sitios',
      'Sol calculado · marea por comprobar',
    ],
    note: 'Las generaciones de pago enseñan el coste antes, en el propio botón. Nada se gasta sin un sí.',
  },
  pricing: {
    /** `{tax}` es el nombre del impuesto que envía el servicio («IVA»). */
    kickerTax: 'Precios · {tax} incluido',
    kicker: 'Precios',
    title: 'Empieza gratis. Paga cuando ruedes más.',
    free: 'Gratis',
    forever: 'Para siempre',
    perMonth: 'Al mes',
    perMonthTax: 'Al mes · {tax} incluido',
    taxFallback: 'IVA',
    trialBadge: { one: '{n} día sin tarjeta', other: '{n} días sin tarjeta' },
    cta: 'Apuntarme',
    editors: { one: '{n} editor', other: '{n} editores' },
    editorsUnlimited: 'Editores sin límite',
    extraEditor: '+{price} cada editor extra',
    projects: { one: '{n} proyecto activo', other: '{n} proyectos activos' },
    projectsUnlimited: 'Proyectos sin límite',
    storageGb: '{n} GB',
    storageTb: '{n} TB',
    storageUnlimited: 'Almacenamiento sin límite',
    creditsMonthly: { one: '{n} crédito de IA al mes', other: '{n} créditos de IA al mes' },
    creditsOnce: { one: '{n} crédito de IA una vez', other: '{n} créditos de IA una vez' },
    audit: { one: 'Registro de auditoría de {n} día', other: 'Registro de auditoría de {n} días' },
    /** Capacidades que el servicio nombra por identificador; una desconocida no se pinta. */
    features: { mcp: 'Claude por MCP', animatic: 'Animatic para Resolve', brand: 'Tu marca' },
    fineViewers: 'Espectadores y clientes, gratis y sin límite en todos los planes.',
    fineTax: 'Los precios llevan el {tax} de España. Al pagar se aplica el impuesto de tu país.',
    /** `{packs}` es la lista de lotes, cada uno con `packItem`, separados por comas. */
    finePacks: 'Créditos sueltos: {packs}.',
    finePacksExpire: {
      one: 'Créditos sueltos: {packs}. Duran {n} mes.',
      other: 'Créditos sueltos: {packs}. Duran {n} meses.',
    },
    packItem: '{credits} por {price}',
    fineOpen:
      'Código abierto (AGPL-3.0): también puedes instalarlo en tu servidor. Hasta 5 editores, gratis.',
  },
  /** Momento 07 cuando la instancia no tiene servicio de planes. */
  open: {
    kicker: 'Código abierto · AGPL-3.0',
    title: 'Tuyo. En tu servidor.',
    body: 'Lightwake es código abierto y autohospedable. Un espacio, hasta 5 editores, gratis; espectadores y clientes sin límite.',
    cta: 'Ver el código',
  },
  end: {
    kicker: 'Lista de espera · 21 jun · 07:26 · Hora dorada',
    kickerNoCloud: '21 jun · 07:26 · Hora dorada',
    title: 'Tu próximo rodaje empieza aquí.',
    body: 'Estamos abriendo Lightwake Cloud poco a poco. Deja tu correo y te avisamos cuando haya sitio.',
    bodyNoCloud: 'Entra y prepara el primero.',
  },
  wait: {
    emailLabel: 'Tu correo',
    emailPlaceholder: 'tu@example.com',
    submit: 'Apuntarme',
    sending: 'Enviando…',
    hint: 'Te escribimos una vez para confirmar el correo. Nada más hasta que haya sitio.',
    sentTitle: 'Revisa tu correo',
    sent: 'Te hemos enviado un enlace para confirmar. Hasta que lo abras no estás en la lista.',
    invalid: 'Ese correo no parece válido. Revísalo.',
    rateLimited: 'Demasiados intentos. Prueba dentro de un rato.',
    unavailable: 'Ahora no podemos apuntarte. Prueba más tarde.',
    unverified: 'No hemos podido comprobar que eres una persona. Prueba otra vez.',
    confirmedKicker: 'Lista de espera · Confirmada',
    confirmedTitle: 'Ya estás en la lista.',
    confirmedBody: 'Te escribiremos cuando haya sitio. No hace falta que hagas nada más.',
    expiredKicker: 'Lista de espera',
    expiredTitle: 'Ese enlace ya no vale.',
    expiredBody: 'Ha caducado o ya se usó. Apúntate otra vez y te enviamos uno nuevo.',
    needsScript: 'Para apuntarte hace falta JavaScript. Actívalo y recarga la página.',
    back: 'Volver al inicio',
    retry: 'Apuntarme otra vez',
  },
  footer: {
    help: 'Ayuda',
    clipper: 'Extensión para Chrome',
    source: 'GitHub',
    rights: '© {year} Lightwake · AGPL-3.0',
  },
  /** Rótulos del visor sobre la escena 3D: [título, detalle]. */
  tags: {
    shot11: ['Plano 1.1 · Muelle viejo', 'Espigón norte · 200 mm'],
    shot12: ['Plano 1.2 · Pasarela', 'Junto a los norays · 50 mm'],
    shot21: ['Plano 2.1 · Lonja', 'Nave de subasta · 85 mm'],
    shot13: ['Plano 1.3 · Faro de Punta Gris', 'Mirador · dron 24 mm'],
    sunrise: ['Sale el sol · 06:42', 'Azimut 56° · calculado'],
    golden: ['Hora dorada', 'Hasta las 07:26'],
    blue: ['Hora azul', '06:07 – 06:22'],
    tide: ['Marea', 'Sin fuente · compruébalo'],
    camera: ['Cámara · plano 1.1', 'Hora azul · trípode'],
  },
  hud: {
    /** `{time}` es la hora del ejemplo, «06:12». */
    clock: 'Ejemplo · «Marea baja» · 21 jun · {time}',
    light: 'Luz · {light}',
    lights: { night: 'Noche', blue: 'Hora azul', first: 'Primera luz', golden: 'Hora dorada' },
    sun: 'Sol · sale 06:42 · azimut 56°',
    shot: 'Plano 1.1 · pide hora azul · 06:07–06:22',
    tide: 'Marea · sin fuente · compruébalo',
    /** `{tc}` es el código de tiempo «00:00:04:12». */
    timecode: 'Plano 1.1 · Muelle viejo · {tc} · Animatic 2:00',
  },
};
