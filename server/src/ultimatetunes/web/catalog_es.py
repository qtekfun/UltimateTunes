# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Spanish catalog of the web player (`web/i18n.py`). English text → Spanish text."""

ES: dict[str, str] = {
    "%(count)s songs": "%(count)s canciones",
    "Add to a playlist": "Añadir a una lista",
    "Add to favourites": "Añadir a favoritos",
    "Albums": "Álbumes",
    "Artists": "Artistas",
    "Artists, albums, songs": "Artistas, álbumes, canciones",
    "Back to Listen Now": "Volver a Escuchar",
    "Clear": "Vaciar",
    "Close": "Cerrar",
    "Delete playlist": "Borrar la lista",
    "Favourites": "Favoritos",
    "The whole library": "Toda la biblioteca",
    "Fetching from YouTube Music…": "Obteniendo de YouTube Music…",
    "Go to album": "Ir al álbum",
    "Go to artist": "Ir al artista",
    "Library": "Biblioteca",
    "Listen Now": "Escuchar",
    "Lyrics": "Letra",
    "More": "Más",
    "New": "Nueva",
    "New playlist": "Nueva lista",
    "New playlist name": "Nombre de la nueva lista",
    "Next": "Siguiente",
    "Next page": "Página siguiente",
    "No albums yet.": "Todavía no hay álbumes.",
    "No albums.": "Sin álbumes.",
    "No artists yet.": "Todavía no hay artistas.",
    "No lyrics for this song.": "No hay letra para esta canción.",
    "No playlists yet.": "Todavía no hay listas.",
    "No results for “%(query)s”.": "No hay resultados para «%(query)s».",
    "Not in your library yet: the first play fetches it": (
        "Aún no está en tu biblioteca: la primera reproducción la descarga"
    ),
    "Not playing": "Sin reproducción",
    "Nothing in your favourites yet: tap the heart on a song, an album or an artist.": (
        "Aún no tienes favoritos: pulsa el corazón de una canción, un álbum o un artista."
    ),
    "Password": "Contraseña",  # nosec B105 - a UI label, not a secret
    "Play": "Reproducir",
    "Play later": "Reproducir después",
    "Play next": "Reproducir a continuación",
    "Play or pause": "Reproducir o pausar",
    "Player": "Reproductor",
    "Playlists": "Listas",
    "Position": "Posición",
    "Previous": "Anterior",
    "Previous page": "Página anterior",
    "Recently added": "Añadido recientemente",
    "Recently played": "Escuchado recientemente",
    "Reload": "Recargar",
    "Remove": "Quitar",
    "Remove from favourites": "Quitar de favoritos",
    "Remove from this playlist": "Quitar de esta lista",
    "Search": "Buscar",
    "Search your library and YouTube Music. Songs that are not in your library yet are fetched"
    " the first time you play them.": (
        "Busca en tu biblioteca y en YouTube Music. Las canciones que aún no están en tu"
        " biblioteca se descargan la primera vez que las reproduces."
    ),
    "Sections": "Secciones",
    "Shuffle": "Aleatorio",
    "Sign in": "Entrar",
    "Sign in with your account to listen in the browser.": (
        "Entra con tu cuenta para escuchar en el navegador."
    ),
    "Sign out": "Salir",
    "Something went wrong": "Algo ha fallado",
    "Songs": "Canciones",
    "Start radio": "Crear emisora",
    "Starting radio…": "Creando la emisora…",
    "The queue is empty.": "La cola está vacía.",
    "This playlist is empty. Add songs from their menu (···).": (
        "Esta lista está vacía. Añade canciones desde su menú (···)."
    ),
    "This song cannot be played right now.": "Esta canción no se puede reproducir ahora.",
    "This song could not be fetched.": "No se pudo obtener esta canción.",
    "Up next": "A continuación",
    "Username": "Usuario",
    "Volume": "Volumen",
    "Waiting for a download slot…": "Esperando turno de descarga…",
    "Your library is empty. Search for music to start.": (
        "Tu biblioteca está vacía. Busca música para empezar."
    ),
    "UltimateTunes server is running.": "El servidor de UltimateTunes está funcionando.",
    "Version %(version)s": "Versión %(version)s",
    # Settings, imports, the player and the now-playing view.
    "%(matched)s of %(total)s found": "%(matched)s de %(total)s encontradas",
    "12 characters or more. Changing it signs out your other devices and browsers.": (
        "12 caracteres o más. Al cambiarla se cierra la sesión en tus otros dispositivos y "
        "navegadores."
    ),
    "A CSV with title and artist columns, an Exportify CSV, or Spotify's JSON export."
    " Up to 1 MiB.": (
        "Un CSV con columnas de título y artista, un CSV de Exportify o la exportación JSON de "
        "Spotify. Hasta 1 MiB."
    ),
    "Account": "Cuenta",
    "Actions": "Acciones",
    "Add songs to your favourites and a station for each one appears here. You can also start a "
    "radio from any song's menu (···).": (
        "Añade canciones a tus favoritos y aquí aparecerá una emisora por cada una. También "
        "puedes crear una emisora desde el menú (···) de cualquier canción."
    ),
    "Album": "Álbum",
    "Appearance": "Apariencia",
    "Artist": "Artista",
    "Artist radio": "Emisoras de artistas",
    "CSV (title, artist)": "CSV (título, artista)",
    "Change password": "Cambiar la contraseña",
    "Sign out every device": "Cerrar sesión en todos los dispositivos",
    (
        "Revokes every API key of your account and ends every browser session, this one too."
        " Each device then needs a new key."
    ): (
        "Revoca todas las claves API de tu cuenta y cierra todas las sesiones del navegador,"
        " también esta. Cada dispositivo necesitará una clave nueva."
    ),
    "Yes, sign out every device": "Sí, cerrar sesión en todos los dispositivos",
    "Tick the box to confirm signing out every device.": (
        "Marca la casilla para confirmar el cierre de sesión en todos los dispositivos."
    ),
    "Close now playing": "Cerrar la reproducción",
    "Create and add": "Crear y añadir",
    "Created": "Creada",
    "Current password": "Contraseña actual",
    "Dark": "Oscuro",
    "Devices and API keys": "Dispositivos y claves de API",
    "Done": "Terminada",
    "Download failed": "Descarga fallida",
    "Download requested.": "Descarga solicitada.",
    "Download to the library": "Descargar a la biblioteca",
    "Downloading": "Descargando",
    "Drag songs to reorder them, or use the arrows.": (
        "Arrastra las canciones para reordenarlas o usa las flechas."
    ),
    "Edit": "Editar",
    "English": "English",
    "Español": "Español",
    "Exportify CSV": "CSV de Exportify",
    "Failed": "Fallida",
    "File": "Archivo",
    "Finding the songs": "Buscando las canciones",
    "Format": "Formato",
    "Found": "Encontrada",
    "From YouTube Music or YouTube": "Desde YouTube Music o YouTube",
    "From a file": "Desde un archivo",
    "Import": "Importar",
    "Import a playlist": "Importar una lista",
    "Imported playlist": "Lista importada",
    "In your library": "En tu biblioteca",
    "Kept in this browser only.": "Se guarda solo en este navegador.",
    "Key revoked.": "Clave revocada.",
    "Keyboard shortcuts": "Atajos de teclado",
    "Language": "Idioma",
    "Language saved.": "Idioma guardado.",
    "Last used": "Último uso",
    "Light": "Claro",
    "Loading lyrics…": "Cargando la letra…",
    "More for %(title)s": "Más opciones de %(title)s",
    "Most played": "Lo más escuchado",
    "Move down": "Bajar",
    "Move up": "Subir",
    "Name": "Nombre",
    "Name (optional)": "Nombre (opcional)",
    "Never": "Nunca",
    "New password": "Contraseña nueva",
    "No API keys.": "No hay claves de API.",
    "No imports yet.": "Todavía no hay importaciones.",
    "Not downloaded": "Sin descargar",
    "Not found": "No encontrada",
    "Now playing": "Reproduciendo",
    "Open now playing": "Abrir la reproducción",
    "Open the playlist": "Abrir la lista",
    "Pages": "Páginas",
    "Password changed. Other devices were signed out.": (
        "Contraseña cambiada. Se ha cerrado la sesión en los otros dispositivos."
    ),
    "Pending": "Pendiente",
    "Play %(title)s": "Reproducir %(title)s",
    "Playlist": "Lista",
    "Playlist link": "Enlace de la lista",
    "Previous or next song": "Canción anterior o siguiente",
    "Progress": "Progreso",
    "Queued": "En cola",
    "Radio": "Radio",
    "Reading the playlist": "Leyendo la lista",
    "Rename": "Renombrar",
    "Repeat the new password": "Repite la contraseña nueva",
    "Repeat: all": "Repetir: todo",
    "Repeat: off": "Repetir: no",
    "Repeat: one": "Repetir: una",
    "Revoke": "Revocar",
    "Revoke %(name)s": "Revocar %(name)s",
    "Same as the browser": "Como el navegador",
    "Same as the system": "Como el sistema",
    "Save language": "Guardar el idioma",
    "Seek 5 seconds": "Avanzar o retroceder 5 segundos",
    "Settings": "Ajustes",
    "Shuffle the queue": "Mezclar la cola",
    "Signed in as %(name)s.": "Sesión iniciada como %(name)s.",
    "Skip to content": "Saltar al contenido",
    "Space": "Espacio",
    "Spotify JSON": "JSON de Spotify",
    "The app and other music players use these keys. Create new ones in the app or ask an "
    "administrator.": (
        "La app y otros reproductores usan estas claves. Crea nuevas en la app o pídeselas a un "
        "administrador."
    ),
    "The current password is wrong.": "La contraseña actual no es correcta.",
    "The new password needs 12 to 1024 characters.": (
        "La contraseña nueva necesita de 12 a 1024 caracteres."
    ),
    "The new passwords do not match.": "Las contraseñas nuevas no coinciden.",
    "Theme": "Tema",
    "This album has no songs.": "Este álbum no tiene canciones.",
    "Waiting to start": "Esperando para empezar",
    "YouTube Music": "YouTube Music",
    "Your imports": "Tus importaciones",
    "Your stations": "Tus emisoras",
    # Messages of the code (`routes.MESSAGES`).
    "Your session has ended. Sign in again.": "Tu sesión ha terminado. Vuelve a entrar.",
    "The form expired or came from another site. Reload and retry.": (
        "El formulario caducó o vino de otro sitio. Recarga y vuelve a intentarlo."
    ),
    "Wrong username or password.": "Usuario o contraseña incorrectos.",
    "Too many attempts. Wait and try again.": "Demasiados intentos. Espera y vuelve a probar.",
    # Two-factor authentication (feat/totp-2fa)
    "Two-factor authentication": "Autenticación de doble factor",
    "Two-step verification": "Verificación en dos pasos",
    "Authentication code": "Código de autenticación",
    "Verify": "Verificar",
    "That code is wrong.": "Ese código es incorrecto.",
    "Your sign-in expired. Start again.": "Tu inicio de sesión caducó. Empieza de nuevo.",
    "Set up two-factor authentication to continue.": (
        "Configura la autenticación de doble factor para continuar."
    ),
    "Enter the 6-digit code from your authenticator app, or one of your recovery codes.": (
        "Introduce el código de 6 dígitos de tu aplicación de autenticación, o uno de tus"
        " códigos de recuperación."
    ),
    "Two-factor authentication is off.": "La autenticación de doble factor está desactivada.",
    "Save these recovery codes now: each one works once if you lose your authenticator. They"
    " are shown only this once.": (
        "Guarda ahora estos códigos de recuperación: cada uno sirve una sola vez si pierdes tu"
        " autenticador. Se muestran solo esta vez."
    ),
    "Two-factor authentication is on.": "La autenticación de doble factor está activada.",
    "Recovery codes left: %(count)s.": "Códigos de recuperación restantes: %(count)s.",
    "Generate new recovery codes": "Generar nuevos códigos de recuperación",
    "The server requires two-factor authentication for your account, so it cannot be turned off.": (
        "El servidor exige la autenticación de doble factor en tu cuenta, así que no se puede"
        " desactivar."
    ),
    "Turn off two-factor authentication": "Desactivar la autenticación de doble factor",
    "The server requires two-factor authentication for your account.": (
        "El servidor exige la autenticación de doble factor en tu cuenta."
    ),
    "Scan this code with an authenticator app, or type the secret by hand.": (
        "Escanea este código con una aplicación de autenticación, o escribe el secreto a mano."
    ),
    "Secret": "Secreto",
    "Enter the code from the app to confirm": (
        "Introduce el código de la aplicación para confirmar"
    ),
    "Confirm and turn on": "Confirmar y activar",
    "Protect your account with a code from an authenticator app, on top of your password. The"
    " app's API keys are not affected.": (
        "Protege tu cuenta con un código de una aplicación de autenticación, además de tu"
        " contraseña. Las claves de API de la app no se ven afectadas."
    ),
    "Set up two-factor authentication": "Configurar la autenticación de doble factor",
    "QR code for your authenticator app": "Código QR para tu aplicación de autenticación",
    "iPods": "iPods",
    "Manage your iPods": "Gestiona tus iPods",
    "iPod removed.": "iPod eliminado.",
    "Saved.": "Guardado.",
    "The size limit must be a whole number of GB (or empty).": (
        "El límite de tamaño debe ser un número entero de GB (o vacío)."
    ),
    (
        "An iPod appears here the first time you sync it with the helper program on your "
        "computer. Choose what it carries; the helper copies it the next time you sync."
    ): (
        "Un iPod aparece aquí la primera vez que lo sincronizas con el programa auxiliar de tu "
        "ordenador. Elige qué lleva; el programa lo copia la próxima vez que sincronices."
    ),
    "Last sync: %(status)s, %(added)s added, %(removed)s removed": (
        "Última sincronización: %(status)s, %(added)s añadidas, %(removed)s quitadas"
    ),
    "Never synced.": "Nunca sincronizado.",
    "Size limit (GB, empty for none)": "Límite de tamaño (GB, vacío para ninguno)",
    "Carries": "Lleva",
    "Save": "Guardar",
    "Remove this iPod": "Quitar este iPod",
    "Chosen: %(songs)s songs, about %(size)s GB.": (
        "Elegidas: %(songs)s canciones, unos %(size)s GB."
    ),
    "What you untick leaves the iPod on the next sync.": (
        "Lo que desmarques se quita del iPod en la siguiente sincronización."
    ),
    "Find by title, artist or album": ("Buscar por título, artista o álbum"),
    "Choose at most 2000 songs, playlists and albums.": (
        "Elige como máximo 2000 canciones, listas y álbumes."
    ),
    "No iPods yet.": "Todavía no hay iPods.",
    "The last sync of this iPod did not finish. Put the previous library back, then choose it"
    " again.": (
        "La última sincronización de este iPod no terminó. Repón la biblioteca anterior y"
        " vuelve a elegirlo."
    ),
    "This removes more songs than it keeps. Continue? Songs to remove:": (
        "Esto borra más canciones de las que mantiene. ¿Continuar? Canciones a borrar:"
    ),
    "Sync from this browser": "Sincronizar desde este navegador",
    "Plug in the iPod, press the button and choose its drive. Nothing is installed.": (
        "Conecta el iPod, pulsa el botón y elige su unidad. No se instala nada."
    ),
    "Leave only what is chosen here (removes every other song from the iPod)": (
        "Dejar solo lo elegido aquí (borra del iPod todas las demás canciones)"
    ),
    "Choose the iPod…": "Elegir el iPod…",
    "To add:": "Se añaden:",
    "To remove:": "Se borran:",
    "Kept:": "Se mantienen:",
    "Waiting for a copy:": "Esperando copia:",
    "See the list": "Ver la lista",
    "Sync now": "Sincronizar ahora",
    "Put the previous library back": "Reponer la biblioteca anterior",
    "A new iPod appears above after you choose it. Tick what it carries, save, and choose it "
    "again.": (
        "Un iPod nuevo aparece arriba después de elegirlo. Marca lo que quieres que lleve, "
        "guarda y vuelve a elegirlo."
    ),
    "Loading the sync engine (the first time takes a while)…": (
        "Cargando el motor de sincronización (la primera vez tarda un poco)…"
    ),
    "Reading the iPod…": "Leyendo el iPod…",
    "Check the changes and press “Sync now”.": "Revisa los cambios y pulsa «Sincronizar ahora».",
    "Some copies are still being made. Choose the iPod again in a few minutes.": (
        "Todavía se están generando copias. Vuelve a elegir el iPod en unos minutos."
    ),
    "Preparing covers": "Preparando carátulas",
    "Preparing the new library": "Preparando la nueva biblioteca",
    "Taking songs off the library": "Quitando canciones de la biblioteca",
    "Checking the new library": "Comprobando la nueva biblioteca",
    "Keeping a copy of the library…": "Guardando una copia de la biblioteca…",
    "Copying songs, do not unplug the iPod": "Copiando canciones, no desconectes el iPod",
    "Writing the library, do not unplug the iPod": (
        "Escribiendo la biblioteca, no desconectes el iPod"
    ),
    "Removing old songs, do not unplug the iPod": (
        "Borrando canciones antiguas, no desconectes el iPod"
    ),
    "Putting the old library back, do not unplug the iPod": (
        "Reponiendo la biblioteca anterior, no desconectes el iPod"
    ),
    "Done. Eject the iPod before unplugging it.": "Listo. Expulsa el iPod antes de desconectarlo.",
    "There is more to copy: press “Sync now” before ejecting.": (
        "Queda más por copiar: pulsa «Sincronizar ahora» antes de expulsarlo."
    ),
    "The previous library is back. Eject the iPod before unplugging it.": (
        "La biblioteca anterior está repuesta. Expulsa el iPod antes de desconectarlo."
    ),
    "The sync stopped:": "La sincronización se ha parado:",
    "This browser cannot write to a drive. Use Chrome, Chromium or Edge on a computer (in Brave,"
    " turn on brave://flags/#file-system-access-api).": (
        "Este navegador no puede escribir en una unidad. Usa Chrome, Chromium o Edge en un"
        " ordenador (en Brave, activa brave://flags/#file-system-access-api)."
    ),
    "The iPod is full.": "El iPod está lleno.",
    "Without a copy (it failed):": "Sin copia (ha fallado):",
    "On Linux the browser refuses a drive under /run/media. Show it elsewhere first (sudo mount"
    " --bind /run/media/USER/IPOD /mnt/ipod), choose /mnt/ipod, and run sudo umount /mnt/ipod"
    " before ejecting.": (
        "En Linux el navegador rechaza una unidad bajo /run/media. Muéstrala antes en otra ruta"
        " (sudo mount --bind /run/media/USUARIO/IPOD /mnt/ipod), elige /mnt/ipod y ejecuta"
        " sudo umount /mnt/ipod antes de expulsarla."
    ),
    "The iPod is up to date. “Sync now” only brings back what was played on it.": (
        "El iPod está al día. «Sincronizar ahora» solo recoge lo que se ha escuchado en él."
    ),
    "Nothing is chosen for this iPod yet: tick what it carries above, save, and choose it again.": (
        "Este iPod aún no tiene nada elegido: marca arriba lo que quieres que lleve, guarda y"
        " vuelve a elegirlo."
    ),
    "Done, but the server could not be told. It is sent when you choose this iPod again. Eject it"
    " before unplugging it.": (
        "Listo, pero no se ha podido avisar al servidor. Se enviará cuando vuelvas a elegir este"
        " iPod. Expúlsalo antes de desconectarlo."
    ),
    "That folder is not an iPod: choose the iPod's drive itself.": (
        "Esa carpeta no es un iPod: elige la propia unidad del iPod."
    ),
    "The sync engine could not start.": "El motor de sincronización no ha podido arrancar.",
    "The server did not answer as expected": "El servidor no ha respondido como debía",
    "Songs already copied stay on the iPod: press “Sync now” to carry on.": (
        "Las canciones ya copiadas se quedan en el iPod: pulsa «Sincronizar ahora» para seguir."
    ),
    "A downloaded song did not match.": "Una canción descargada no coincide.",
    "A file was not written correctly.": "Un fichero no se ha escrito bien.",
    "There is no copy of this iPod's library in this browser.": (
        "No hay copia de la biblioteca de este iPod en este navegador."
    ),
    "ok": "correcta",
    "partial": "parcial",
    "failed": "fallida",
    "cancelled": "cancelada",
}
