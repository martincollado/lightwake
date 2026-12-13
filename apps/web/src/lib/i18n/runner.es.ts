// SPDX-License-Identifier: AGPL-3.0-or-later
// «Conecta tu Mac»: cómo instalar y conectar el programa del Mac (lightwake-local) y de dónde sacar la
// carpeta de la tarjeta. Bloque propio del catálogo: el inglés (runner.en.ts) se tipa desde esta
// forma, así que una clave que falte rompe la compilación. Se sirve con `runnerCopy(locale)`.
export const runnerEs = {
  title: 'Conecta tu Mac',
  firstTime: '¿Primera vez? Cómo conectar tu Mac',
  intro:
    'Este paso se hace en el Mac donde están las tarjetas y DaVinci Resolve, no en el navegador. Tarda unos minutos y solo se hace una vez.',
  openTerminal:
    'Abre la Terminal: pulsa ⌘ + Espacio, escribe «Terminal» y pulsa Intro. Pega ahí cada comando y pulsa Intro.',
  stepInstallTitle: 'Instala uv (una vez)',
  stepInstallBody:
    'uv es el programa que descarga y arranca el de Lightwake. No hace falta tener Python: uv trae el suyo.',
  stepInstallAlt: 'o, si usas Homebrew:',
  stepInstallDocs: 'Más opciones en la documentación de uv',
  stepFfmpegBody: 'Para sacar los fotogramas de las tomas también hace falta ffmpeg (una vez):',
  stepConnectTitle: 'Conecta el Mac con tu Lightwake',
  stepConnectToken: 'Crea un token en',
  stepConnectTokenLink: 'Cuenta › Conexiones MCP',
  stepConnectTokenAfter: 'y cópialo. Luego ejecuta:',
  stepConnectHidden:
    'Te pide el token y no lo enseña mientras lo pegas. Se guarda solo en este Mac, en tu carpeta de ajustes, y se revoca cuando quieras desde el mismo sitio.',
  stepFolderTitle: 'Busca la carpeta de la tarjeta',
  stepFolderBody:
    'Conecta la tarjeta (o la cámara por USB). Aparece en el Finder, en «Ubicaciones», con el nombre de la tarjeta, y su carpeta es /Volumes/NOMBRE_DE_LA_TARJETA.',
  stepFolderWhere:
    'Los vídeos suelen estar en DCIM/… (Nikon y casi todas las cámaras, drones DJI, Osmo y Action) o en PRIVATE/M4ROOT/CLIP (Sony). Elige la carpeta que tiene los clips dentro.',
  stepFolderDrag:
    'Truco: copia el comando, pégalo en la Terminal tal cual (acaba en «--folder ») y arrastra la carpeta desde el Finder hasta la ventana de la Terminal: se escribe sola su ruta.',
  folderLabel: 'Carpeta de la tarjeta (opcional)',
  folderPlaceholder: '/Volumes/NOMBRE_DE_LA_TARJETA/DCIM/100NIKON',
  folderHint:
    'Si la escribes aquí, el comando de abajo sale completo, con las comillas necesarias.',
  runTitle: 'Lanza el comando',
  runWhere: 'Se ejecuta en el Mac, no aquí.',
  rushesWhat:
    'Saca un fotograma de cada toma y sube solo esos fotogramas: el vídeo no sale del Mac.',
  conformWhat:
    'Monta en DaVinci Resolve la línea de tiempo con las tomas en el orden del montaje. DaVinci Resolve tiene que estar abierto.',
  resolveWhat:
    'Monta el animatic en DaVinci Resolve con los planos, la voz y la música de este paquete. DaVinci Resolve tiene que estar abierto.',
  executeTitle: 'Qué hace «--execute»',
  executeBody:
    'Con «--execute» el comando hace el trabajo de verdad. Sin él solo ensaya: cuenta lo que haría y no escribe ni sube nada. Quítalo si quieres probar antes.',
  copy: 'Copiar',
  copyCommand: 'Copiar comando',
  copied: 'Copiado',
  copyByHand: 'Cópialo a mano',
  copyFailed: 'No se pudo copiar; selecciona el comando y cópialo a mano.',
  folderToken: '‹carpeta›',
  upToDate: 'Cada vez comprueba que usa la última versión del programa.',
};
