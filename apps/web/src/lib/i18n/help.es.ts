// SPDX-License-Identifier: AGPL-3.0-or-later
// Ayuda pública (/ayuda, E101 y M101 del diseño). Texto escrito contra lo que hace el producto hoy:
// lo que depende de la edición o de quien administra la instancia lo dice. Las secciones y los
// artículos van por id (el id es el ancla de la URL y el mismo en los dos idiomas); el inglés
// (help.en.ts) se tipa desde esta forma, así que una clave que falte rompe la compilación.
export const helpEs = {
  meta: {
    title: 'Ayuda',
    description:
      'Respuestas cortas para trabajar con Lightwake: el lienzo, la cadena guiada, la captura desde el móvil y el asistente.',
  },
  nav: {
    label: 'Navegación pública',
    help: 'Ayuda',
    privacy: 'Privacidad',
    signIn: 'Entrar',
    openApp: 'Abrir Lightwake',
    menu: 'Menú',
  },
  hero: {
    eyebrow: 'Ayuda',
    title: '¿En qué te ayudamos?',
    lead: 'Respuestas cortas para trabajar con Lightwake: del lienzo a la guía de rodaje en el móvil.',
  },
  search: {
    label: 'Buscar en la ayuda',
    placeholder: 'Busca en la ayuda: boceto, captura, límite de gasto…',
    shortcutHint: 'Pulsa / para buscar',
    clear: 'Borrar la búsqueda',
    results: { one: '{n} resultado para «{query}»', other: '{n} resultados para «{query}»' },
    emptyTitle: 'No hay nada para «{query}»',
    emptyBody: 'Prueba con otra palabra, o entra por una de las secciones.',
  },
  home: {
    sections: 'Secciones de la ayuda',
    articles: { one: '{n} artículo', other: '{n} artículos' },
    contactHint: 'Escríbenos',
  },
  section: {
    nav: 'Secciones',
    breadcrumb: 'Miga de pan',
  },
  fallback: {
    withDesk: 'Escríbenos desde aquí: te contestamos en la campana y por correo.',
    myTickets: 'Mis consultas',
    write: 'Escribir a soporte',
    title: '¿No encuentras lo que buscas?',
    withEmail: 'Cuéntanos qué intentabas hacer y escríbenos.',
    withoutEmail:
      'Esta instancia no publica un correo de contacto: cuéntaselo a quien la administra.',
    seeContact: 'Ver contacto',
  },
  contact: {
    withEmail: [
      'Escribe a {email} si algo no funciona o si echas algo en falta.',
      'Cuéntanos qué intentabas hacer, qué pasó y, si puedes, en qué pantalla.',
    ],
    withoutEmail: [
      'Esta instancia no publica un correo de contacto.',
      'Escribe a quien la administra, con lo que hacías y lo que ocurrió. Si la administras tú, mira la guía de autohospedaje que viene con el código (docs/self-hosting.md).',
    ],
  },
  sections: {
    empezar: {
      title: 'Empezar',
      summary: 'Crea tu primer proyecto con una plantilla, un ejemplo o una frase.',
      articles: {
        'crear-proyecto': {
          title: 'Crear un proyecto',
          body: [
            'Al entrar por primera vez eliges cómo empezar: con una plantilla, explorando el ejemplo o contándole una frase al asistente. También puedes empezar en blanco o importar un proyecto. Nada es definitivo: todo se cambia después.',
            'Las plantillas (corto, documental, pieza de marca, viaje, videoclip o foto) traen partes, planos de ejemplo, criterios de director y la lista «antes de salir».',
          ],
        },
        ejemplo: {
          title: 'Explorar el ejemplo',
          body: [
            '«Marea baja» es un corto inventado de 2 minutos, con 2 partes, 5 planos, sitios y guía de rodaje. Tócalo todo: se puede restaurar.',
          ],
        },
        'desde-una-frase': {
          title: 'Empezar desde una frase',
          body: [
            'Escribe la idea en una frase y el asistente propone el brief, las partes y los planos. No se crea nada hasta que la envías, y aceptas solo lo que quieras.',
            'Necesita que el espacio tenga claves de IA: pregunta a quien lo administra si no ves la opción.',
          ],
        },
        'camino-de-un-proyecto': {
          title: 'El camino de un proyecto',
          body: [
            'Idea (el brief y las tres preguntas del director), planos (sitio, sol, marea y permiso), sonido (voz, música y silencios), rodaje (la guía y el plan del día en el móvil) y montaje (el animatic y el conformado en DaVinci Resolve).',
            'Lightwake prepara y comprueba, no inventa: un dato sin comprobar se marca «por comprobar» y nunca dice «puedes rodar».',
          ],
        },
        'trabajar-con-claude': {
          title: 'Trabajar con Claude por MCP',
          body: [
            'Lightwake se conecta a Claude y a otros agentes por MCP. En Cuenta › Conexiones MCP tienes la dirección de tu instancia y el comando para conectar Claude Code, y puedes crear tus propios tokens.',
            'Un token actúa con tu rol: si eres lector, solo lee. Lo que Claude crea aparece en tus proyectos.',
          ],
        },
      },
    },
    lienzo: {
      title: 'Lienzo y cadena guiada',
      summary:
        'Ordena los planos en partes, sigue la cadena del brief al montaje y dibuja bocetos sobre el lienzo.',
      articles: {
        'un-proyecto-dos-vistas': {
          title: 'Lienzo y cadena: un solo proyecto',
          body: [
            'El lienzo y la cadena guiada son el mismo proyecto visto de dos maneras. El lienzo coloca tarjetas que apuntan a los datos del proyecto; no los contiene.',
            'Por eso quitar un nodo del lienzo no borra el plano ni nada de lo que representa.',
          ],
        },
        'etapas-de-la-cadena': {
          title: 'Qué significa cada etapa de la cadena guiada',
          body: [
            'La cadena recorre el proyecto en once etapas: visión, estilo, textos, partes, planos, realidad, viñetas, sonido, animatic, guía y rodaje.',
            'Las etapas no obligan a nada: puedes saltar de una a otra. Cada una dice qué entra, qué sale, cuándo se da por lista y qué falta; con «Copiar para Claude» llevas esa etapa a tu conversación con Claude.',
          ],
        },
        'nodos-del-lienzo': {
          title: 'Qué hay en el lienzo',
          body: [
            'Planos, partes (grupos con borde discontinuo), bloques de voz, sitios, documentos y permisos, notas, imágenes, archivos, enlaces, títulos y bocetos, además de vistas como el storyboard o el tablero de rodaje.',
            'Una nota se puede convertir en plano. Si arrastras archivos al lienzo, se suben como nodos.',
          ],
        },
        'herramientas-del-lienzo': {
          title: 'Herramientas del lienzo',
          body: [
            'La barra tiene seleccionar, mano, nota, nuevo plano y conectar, además del zoom, encajar la vista, el minimapa, saltar a una parte y ordenar (por partes, por sitios o por tiempo).',
            'Con dos o más planos seleccionados aparece una barra de lote: mapa, ordenar por sol, agrupar, comprobar la realidad, generar viñetas o preparar la guía con ellos. Con el zoom por debajo del 45 %, los planos se ven como bloques compactos.',
          ],
        },
        'dibujar-un-boceto': {
          title: 'Dibujar un boceto a mano en el lienzo',
          body: [
            'En la barra, «Nuevo boceto» crea un nodo y abre el modo de dibujo: lápiz, goma, deshacer y cuatro tintas (negro, rojo, azul y ámbar). «Listo» o Esc salen del modo; se guarda solo.',
            'Está pensado para tableta: el Apple Pencil da presión a la pluma y al lápiz (con el dedo el grosor es fijo), y con un lápiz a la vista el dedo mueve el lienzo en vez de dibujar. En pantallas de menos de 768 px los bocetos solo se ven. Además de la pluma hay lápiz, rotulador, subrayador (queda debajo de la tinta), goma por trazo o por zona, lazo para mover, recolorear o borrar, y formas (línea, flecha, rectángulo y elipse), los únicos trazos que se cierran. Un boceto admite hasta 400 trazos.',
          ],
        },
        'pedir-al-lienzo': {
          title: 'Pedir algo al lienzo',
          body: [
            'Con ⌘K (Ctrl+K en Windows y Linux) pides algo a todo el tablero o a la selección. La respuesta llega como propuesta: nodos fantasma con borde discontinuo y una lista de cambios que marcas o desmarcas antes de aceptar.',
            'Los cambios de pago vienen sin marcar, con su coste, y no se aceptan desde ahí. Necesita claves de IA en el espacio.',
          ],
        },
        'comentar-y-colaborar': {
          title: 'Comentar y trabajar en equipo',
          body: [
            'La tecla C activa y desactiva el modo comentario. Ves los cursores de las demás personas en vivo y puedes seguir a alguien para ver lo que ve; Esc deja de seguir.',
            'Qué puede hacer cada persona depende de su rol en el espacio y en el proyecto.',
          ],
        },
        'atajos-de-teclado': {
          title: 'Atajos de teclado',
          body: [
            '⌘K o Ctrl+K: pedir al lienzo. C: comentar. A: abrir o cerrar el panel del asistente. Esc: dejar de seguir a alguien o salir del modo boceto. /: buscar en esta ayuda.',
            'Los atajos de letra no actúan mientras escribes en un campo.',
          ],
        },
      },
    },
    captura: {
      title: 'Captura desde el móvil',
      summary: 'Guarda fotos, enlaces y notas desde otra app hacia tu espacio.',
      articles: {
        'que-es-la-captura': {
          title: 'Qué es la captura',
          body: [
            'Es mandar lo que encuentras a las Referencias de tu espacio, y si quieres a un proyecto o a un plano. Si no eliges destino, va al buzón. Lo hacen la app del móvil, con la hoja de compartir de iOS y Android, y la extensión del navegador.',
            'La licencia y el autor nunca se rellenan solos: la referencia queda marcada para que los pongas tú.',
          ],
        },
        'conectar-la-app': {
          title: 'Conectar la app del móvil',
          body: [
            'La app inicia sesión contra tu instancia: se abre una página de Lightwake donde aceptas un único permiso, el de guardar referencias. No hay ningún token que copiar a mano.',
            'Solo capturan los propietarios y los editores; un lector o un cliente no puede.',
          ],
        },
        'extension-del-navegador': {
          title: 'La extensión del navegador',
          body: [
            'El botón de la barra (o Ctrl+Mayús+S, Cmd+Mayús+S en Mac) abre una ventana con tres pestañas: Página (enlace y título), Imagen (una captura de la pestaña visible o la imagen sobre la que hiciste clic derecho) y Selección (el texto seleccionado, guardado como cita). También puedes hacer clic derecho en una imagen o un texto y elegir «Guardar en Lightwake».',
            'Se instala desde la Chrome Web Store, como «Lightwake Clipper» (chromewebstore.google.com/detail/nimiejpdhffjkpobdhhlehlpdmpmamdc). Si tienes tu propia instancia, también puedes compilarla y cargarla sin empaquetar (docs/clipper.md, en el código). Al conectarla se abre una pestaña de Lightwake y, si ya has entrado, solo aceptas.',
          ],
        },
        'destino-y-formatos': {
          title: 'Destino, duplicados y formatos',
          body: [
            'Eliges buzón, un proyecto o un plano, y puedes añadir una nota. Si lo que guardas ya estaba (la misma imagen, el mismo enlace o el mismo texto), no se duplica: se devuelve la referencia que ya existe.',
            'Las imágenes pueden ser JPEG, PNG, WebP o HEIC, de hasta 25 MiB. Una página sin imagen se guarda como enlace. El servidor nunca descarga la imagen de una página por su cuenta.',
          ],
        },
        'desconectar-y-caducidad': {
          title: 'Desconectar y caducidad del permiso',
          body: [
            'El permiso de captura solo sirve para guardar referencias. En la extensión, «Desconectar» lo revoca también en el servidor.',
            'Si no usas un cliente en 30 días, te pide conectar de nuevo. Si te quitan del espacio o cambian tu rol, el cliente deja de funcionar en cuestión de segundos.',
          ],
        },
      },
    },
    asistente: {
      title: 'Asistente',
      summary: 'Qué puede proponer, qué ve y cómo valorar sus respuestas.',
      articles: {
        'que-es-el-asistente': {
          title: 'Qué es el asistente',
          body: [
            'Es un especialista por etapa, presente en cada pantalla: Guionista, Director, Localizador, Director de arte, Montador de sonido y Ayudante de dirección. Lo elige la pantalla en la que estás.',
            'La insignia de la barra superior muestra el especialista y su estado, y la tecla A abre y cierra su panel.',
          ],
        },
        'que-ve-el-asistente': {
          title: 'Qué ve y de dónde salen las cifras',
          body: [
            'Lee los datos de la pantalla y del proyecto. Las cifras de sus avisos no las calcula el modelo: salen de comprobaciones fijas (criterios de director, pendientes, sol, solapes de voz, duración contra el objetivo y gasto del mes) y llevan su fuente.',
            'Los avisos se ven aunque no haya clave de IA; solo la conversación necesita un modelo.',
          ],
        },
        'aceptar-propuestas': {
          title: 'Aceptar o descartar propuestas',
          body: [
            'El asistente propone, tú decides. Las propuestas llegan como tarjetas (y como nodos fantasma en el lienzo) y puedes aceptarlas enteras, aceptar solo parte o descartarlas.',
            'Nada que cueste dinero se aplica sin tu sí: el botón enseña el coste estimado antes de aprobar.',
          ],
        },
        'lo-que-no-hace': {
          title: 'Lo que el asistente no hace',
          body: [
            'No da veredictos: nunca dice «puedes rodar», «todo listo» ni «está permitido». Una respuesta con ese tipo de frase se retiene y se marca como «respuesta retenida».',
            'Un dato de realidad (horario, permiso, marea, coordenadas) no pasa de «por comprobar» sin una nota con su fuente.',
          ],
        },
        'estados-del-asistente': {
          title: 'Estados: sin clave, tope, sin red',
          body: [
            'La insignia puede decir Activo, Sin clave, Tope, Sin red, Apagado o Sin precio. «Sin clave» significa que el espacio no tiene clave de IA; «Tope», que se alcanzó el límite de gasto.',
            'Las claves de IA las pone el propietario del espacio en Ajustes › Integraciones, y el tope de gasto se ajusta en Ajustes › Gasto.',
          ],
        },
        'valorar-respuestas': {
          title: 'Valorar una respuesta',
          body: [
            'Debajo de cada respuesta hay un pulgar arriba y uno abajo. Con el pulgar abajo puedes añadir una nota (hasta 300 caracteres) con lo que faltaba. Volver a pulsar el pulgar marcado retira la valoración.',
          ],
        },
      },
    },
    cuenta: {
      title: 'Cuenta y plan',
      summary:
        'Perfil, preferencias, equipo y, en Lightwake Cloud, plan y créditos; cómo borrar tu cuenta.',
      articles: {
        'perfil-y-preferencias': {
          title: 'Perfil y preferencias',
          body: [
            'En Cuenta ves tu nombre y tu correo, que vienen del proveedor con el que entras y no se editan aquí. El idioma y el tema (claro, oscuro o el del sistema) son tuyos y valen en cualquier dispositivo.',
            'El idioma de los textos de un proyecto (guion, guía de rodaje) se elige en cada proyecto.',
          ],
        },
        'equipo-y-roles': {
          title: 'Colaboradores y roles',
          body: [
            'Hay cuatro roles: propietario, editor, lector y cliente. Propietarios y editores cuentan como asientos de editor; lectores y clientes pueden ser tantos como haga falta.',
            'Las invitaciones y los accesos por proyecto se gestionan en Ajustes › Equipo y plan (Personas, Invitaciones). El número de editores que admite el espacio depende de la edición y de la licencia.',
          ],
        },
        'conexiones-mcp': {
          title: 'Conexiones MCP y tokens',
          body: [
            'En Cuenta › Conexiones MCP creas y revocas tus tokens. Cada token actúa con tu rol, y la misma pantalla muestra la dirección y el comando para conectar Claude Code.',
          ],
        },
        'plan-y-facturacion': {
          title: 'Plan y facturación (solo en Cloud)',
          body: [
            'Esta pantalla (Ajustes › Plan y facturación) solo existe en Lightwake Cloud, y solo la ve el propietario del espacio. Muestra el plan actual, el uso (editores, proyectos activos y almacenamiento) y permite cambiar de plan; «Gestionar pago y facturas» abre el portal de pagos de Stripe en otra pestaña.',
            'Si Lightwake corre en un servidor propio, no hay planes ni facturación.',
          ],
        },
        'creditos-y-gasto': {
          title: 'Créditos de IA y tope de gasto',
          body: [
            'En Cloud, el saldo de créditos y el tope mensual aparecen en Ajustes › Plan y facturación, donde también se compran créditos. En una instancia propia, la IA va con las claves del espacio.',
            'En los dos casos, Ajustes › Gasto define quién puede aprobar gasto de IA y cuánto, y cada acción de pago enseña su coste antes de confirmarla.',
          ],
        },
        'claves-tope-de-gasto': {
          title: 'Claves propias: tope de gasto y claves restringidas',
          body: [
            'Con tu propia clave, el proveedor te factura a ti cada uso. Antes de pegarla, pon un tope de gasto y alertas en su cuenta, crea una clave solo para Lightwake (en un proyecto aparte y restringida a la API que necesita) y revócala si sospechas que se ha filtrado. Comprobado el 5 dic 2026; las pantallas de los proveedores cambian, así que si algo no coincide, manda su documentación.',
            'Google (Gemini API): en AI Studio, Spend › Monthly spend cap pone un tope mensual por proyecto; es experimental y puede haber un pequeño exceso. Para un corte automático, un presupuesto con «spend cap» en Cloud Billing pausa el servicio al llegar al tope; uno solo de alertas avisa pero no corta. Restringe la clave a la Gemini API. Documentación: aistudio.google.com/docs/billing y docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps.',
            'OpenAI: en el proyecto, Limits › límite mensual con «Enforce a hard limit»; también puedes limitar una clave concreta. Las alertas de gasto avisan pero no cortan. Crea la clave en un proyecto solo para Lightwake y con permisos «Restricted». Documentación: developers.openai.com/api/docs/guides/spend-limits.',
            'Anthropic: en la Console, Spending › Spend limits fija tu propio tope. Un workspace propio para Lightwake puede llevar su tope y acota la clave a ese workspace. Documentación: platform.claude.com/docs/en/manage-claude/workspaces.',
            'En todos los proveedores el tope tarda unos minutos en aplicarse.',
          ],
        },
        'borrar-la-cuenta': {
          title: 'Borrar tu cuenta',
          body: [
            'Se hace en Cuenta › Perfil, con «Borrar mi cuenta…». Antes ves qué se va a borrar y confirmas escribiendo tu correo. Se borra al momento y no se puede deshacer.',
            'Los espacios en los que no hay nadie más se borran enteros, con sus proyectos y ficheros. En los compartidos, los proyectos y los comentarios se quedan para el resto, sin tu nombre.',
            'Si algo lo impide, el diálogo dice qué. Por ejemplo, ser la única persona propietaria de un espacio con más gente (haz propietaria a otra en Ajustes › Personas) o, en Lightwake Cloud, tener una suscripción que se renueva.',
          ],
        },
      },
    },
    contacto: {
      title: 'Contacto',
      summary: 'Escríbenos si algo no funciona o si echas algo en falta.',
      articles: {},
    },
  },
};
