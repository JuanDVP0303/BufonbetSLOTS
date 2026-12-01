# Plan: cinemáticas y videos por casino

Plan de trabajo para la siguiente fase de la rama `feat/animaciones`. Está escrito para
retomarlo en una sesión nueva sin contexto previo.

## 0. Punto de partida (1 de diciembre de 2026)

- **Rama:** `feat/animaciones`, en GitHub y desplegada en `motorprueba.gangabet.mx` (servidor
  `EMAILFIND`, `/var/www/BufonbetSLOTS`). Contiene también todo el trabajo de seguridad
  (`fix/freespins-integrity`).
- **Ya hecho en animación:**
  - Física de rodillos por fotograma: los símbolos caen, el frenado arranca a la velocidad
    que llevaba el rodillo y se pasa un poco del objetivo (`frontend/src/game/Reel.ts`).
  - Desenfoque de movimiento horneado por símbolo (`fx/motionBlur.ts`).
  - Ajustes de física por diseño (`fx/reelTuning.ts`).
  - Slam stop, tiempo mínimo de giro y anticipación secuencial con *riser*
    (`SlotScene.landReels`, `requestSlamStop`, `sfx.riser`).
  - Layout sin huecos: escritorio a todo el ancho y símbolos al 115 % de la celda; en móvil,
    el alto sobrante va a filas, logo y controles.
- **Lo que NO existe todavía:**
  - Una máquina de estados de la ronda: las celebraciones usan `delayedCall` no cancelables
    y se cortan entre sí (ver `ANALISIS_SLOT.md` §3.5).
  - El gran premio escalonado.
  - Las pantallas de free spins.
  - Cualquier reproductor de video aparte del fondo (`background_video`, en DOM, en
    `SlotGameCanvas.tsx`).

### Decisiones ya tomadas con el usuario

1. **Cinemáticas por código siempre** (funcionan en todos los casinos) **y videos opcionales
   por casino**, subidos desde el panel del master. Si un casino tiene video para un momento,
   se usa; si no, o si no carga a tiempo, se usa la cinemática por código.
2. **Móvil y escritorio a la vez** en cada pieza.
3. Un commit por pieza, con test cuando haya backend. Verificación visual en el navegador
   antes de cada commit de frontend.

## 1. Momentos con video

| Momento (`moment`) | Partes | Transparencia | Formato del archivo | Dónde se engancha hoy |
|---|---|---|---|---|
| `bigwin_big`, `bigwin_mega`, `bigwin_super` | intro, loop, outro | Sí | 1080×1080 (sirve a los dos diseños) | `bigWinDesktop` / `celebrateBigWinDesktop`, `bigWinMobile` / `celebrateBigWinMobile` (`SlotScene.ts`) |
| `jackpot` | intro, loop, outro | Sí | 1080×1080 | Igual, con `jackpot_triggered` |
| `fs_intro` | intro (y loop opcional) | No | 1920×1080 y 1080×1920 | `announceFreeSpins` |
| `fs_background` | loop | No | 1920×1080 y 1080×1920 | Nuevo: fondo mientras `freeSpinsRemaining > 0` |
| `fs_outro` | intro y loop | No | 1920×1080 y 1080×1920 | `announceFreeSpinsSummary` |
| `anticipation` (opcional) | loop | Sí | unos 360×1080 | `landReels`, cuando empieza la tensión (`onAnticipationStart`) |
| fondo base | loop | No | horizontal y vertical | Ya existe: `Game.background_video` (sin variante por orientación) |

**Partes separadas, no marcas de bucle dentro de un solo archivo:** saltar con `currentTime`
para hacer un bucle produce un tirón visible. Con archivos separados el bucle es limpio, se
puede mantener mientras sube el contador y saltar directamente a la salida.

**Códecs por parte:**
- **Con transparencia:** `webm` (VP9 con alfa, para Chrome, Firefox, Edge y Android) **y**
  `hevc` (`.mov` HEVC con alfa, para Safari e iOS). Hacen falta los dos.
- **Sin transparencia:** `mp4` (H.264, universal).

## 2. Fases de trabajo (en orden)

### F0. Prueba técnica de la transparencia (hacer lo primero; medio día)

Hay que decidir **dónde se dibuja el video**:

- **(A) `this.add.video` de Phaser**, como textura WebGL. Todo va dentro del canvas y el
  contador del premio se dibuja por encima del video. Es la opción preferida.
- **(B) Un `<video>` del DOM encima del canvas.** La transparencia funciona en todos los
  navegadores, pero el contador tendría que ir también en el DOM, encima del video.

Prueba: un clip VP9 con alfa y otro HEVC con alfa, en Chrome de escritorio, Chrome de Android
y Safari de iPhone **real**. Si (A) mantiene la transparencia en los tres, se usa (A). Si
Safari pierde el alfa en la textura WebGL, se usa (A) en Chrome y (B) en Safari, detrás de la
misma interfaz `CinematicPlayer`.

**Página de prueba (hecha):** `frontend/dev/video-alpha.html`, solo en desarrollo (no entra en
el build). Mide un píxel de la esquina del video para dar un veredicto ✓/✗ en los paneles de
Phaser; el panel del `<video>` del DOM se juzga a simple vista. El botón «Control» reproduce el
mismo clip sin alfa y debe salir ✗: así se sabe que el detector funciona en ese aparato.

- Clips: `frontend/dev/make_alpha_clip.sh` genera `alpha_test.webm` (VP9 con alfa),
  `alpha_test_opaque.mp4` (control) y el máster `alpha_test_4444.mov` (ProRes 4444, no se
  versiona). La versión HEVC con alfa solo se puede sacar en un Mac:
  `avconvert --preset PresetHEVCHighestQualityWithAlpha --source alpha_test_4444.mov --output alpha_test_hevc.mov`.
  La página tiene un selector de archivo para probarla (o la que entregue el diseñador).
- En el teléfono: `cd frontend && npx vite --host 0.0.0.0` y abrir
  `http://<IP del ordenador>:5174/dev/video-alpha.html` desde la misma Wi-Fi (en Fedora puede
  hacer falta `sudo firewall-cmd --add-port=5174/tcp`, que dura hasta reiniciar).

| Navegador | A · Phaser sobre canvas | B · Phaser, canvas transparente | C · `<video>` DOM |
|---|---|---|---|
| Chrome 150 escritorio (Linux), WebM VP9 | ✓ | ✓ | ✓ (a simple vista) |
| Chrome de Android | pendiente | pendiente | pendiente |
| Safari de iPhone, HEVC | pendiente (hace falta el `.mov` HEVC) | pendiente | pendiente |

Elección de códec en el cliente:

```ts
const v = document.createElement("video");
const hevcAlpha = v.canPlayType('video/mp4; codecs="hvc1"') !== "" && /Safari/.test(navigator.userAgent) && !/Chrome|Chromium|Android/.test(navigator.userAgent);
const vp9 = v.canPlayType('video/webm; codecs="vp09.00.10.08"') !== "";
// Con transparencia: HEVC en Safari, WebM en el resto. Sin transparencia: MP4.
```

### F1. Backend: modelo, API, validación y tests

> **Hecho (1 de diciembre de 2026).** `GameVideo` + `VIDEO_MOMENT_RULES` (`app_game/models.py`),
> API en `MasterGameVideosView` / `MasterGameVideoDetailView` (`app_game/api.py`), validación en
> `app_game/uploads.py` y `"videos"` en `build_theme`. Decisiones tomadas al hacerlo:
> - **Sin ffmpeg en el servidor:** WebM (EBML) y MP4/MOV (cajas ISO BMFF) se leen a mano; de
>   ahí salen códec, canal alfa (solo WebM), dimensiones y duración, que se guardan en el modelo.
> - Límites: 4 MB celebraciones y anticipación, 10 MB pantallas completas, como mucho
>   1920×1080 (o 1080×1920) y 30 s. Las celebraciones solo tienen orientación `any`.
> - El bucle de `fs_intro` es la única parte opcional (`optional_parts` en el GET).
> - `GameAssetView` y `SymbolAssetView` validan ahora por contenido (antes un `x.html` quedaba
>   publicado en `/media/`). Los 282 archivos de `media/` local siguen pasando.
> - nginx de motorprueba ya admite 30 MB (`client_max_body_size`): no hay que tocarlo.
>
> Lo que sigue es el diseño original.

- Modelo nuevo en `app_game/models.py`:

  ```python
  class VideoMoment(models.TextChoices):  # bigwin_big, bigwin_mega, bigwin_super, jackpot, fs_intro, fs_background, fs_outro, anticipation
  class VideoPart(models.TextChoices):    # intro, loop, outro
  class VideoCodec(models.TextChoices):   # webm (VP9 alfa), hevc (MOV HEVC alfa), mp4 (H.264)
  class VideoOrientation(models.TextChoices):  # any, landscape, portrait

  class GameVideo(BaseModel):
      game = FK(Game, related_name="videos", on_delete=CASCADE)
      moment, part, codec, orientation  # choices de arriba
      file = FileField(upload_to="themes/video/")
      size_bytes = PositiveIntegerField()
      class Meta: unique_together = ("game", "moment", "part", "codec", "orientation")
  ```

- API (solo master): `GET/POST /api/v1/master/games/<slug>/videos/` (multipart: `moment`,
  `part`, `codec`, `orientation`, `file`) y `DELETE .../videos/<id>/`.
- **Validación obligatoria** (hoy `GameAssetView` acepta cualquier archivo; corregirlo también
  allí, porque `/media/` se sirve desde el mismo dominio del juego):
  - **Extensión y firma real del archivo:**
    - WebM empieza por `1A 45 DF A3`.
    - MP4 y MOV llevan `ftyp` en el byte 4.
    - Para MOV y HEVC, la marca `qt  `, o `hvc1` en la caja de muestras.
  - **Tamaño máximo:** 4 MB para celebraciones y anticipación, 10 MB para fondos y transiciones.
  - El servidor **no tiene `ffprobe`**: o se instala `ffmpeg` (`apt install ffmpeg`) para
    validar duración y dimensiones, o se valida solo la firma y el tamaño, más la duración
    que reporte el navegador al subir.
- `build_theme(game)` (`app_game/services.py`) añade:

  ```json
  "videos": { "bigwin_big": { "intro": { "any": { "webm": "/media/...", "hevc": "/media/..." } }, "loop": {}, "outro": {} } }
  ```

- Tests: subida válida, firma falsa, tamaño excesivo, permisos (solo master), `build_theme`
  con y sin videos, y borrado. La configuración de tests no lee `.env`; ver §4.

### F2. Panel del master (`frontend/src/pages/MasterCasinosPage.tsx`)

> **Hecho (1 de diciembre de 2026)** en `frontend/src/components/CinematicsPanel.tsx`.
> Pendiente: la variante vertical del fondo base (`background_video`), que no es un
> `GameVideo`; habría que añadir un campo o un momento `base_background`.

- Nueva sección **"Cinemáticas (video)"** en la ficha del casino:
  - Una tarjeta por momento, con sus partes y códecs.
  - Vista previa en `<video muted loop playsinline>` sobre fondo de cuadros (para ver la
    transparencia).
  - Peso, duración, botón de borrar y barra de progreso al subir.
- Avisos claros: "falta la versión HEVC: en iPhone se usará la cinemática por código", "falta
  la salida".
- Hoy el campo `background_video` está en `NON_IMAGE_FIELDS` (línea ~77): mantenerlo y
  añadir la variante vertical si se crea `orientation`.

### F3. Máquina de estados de la ronda (requisito para sincronizar videos)

- Nueva clase `RoundDirector` (por ejemplo, `frontend/src/game/fx/roundDirector.ts`):
  - Fases `idle → spinning → landing → presenting → celebrating → feature → idle`.
  - Una **línea de tiempo cancelable**: todos los temporizadores de la ronda pasan por ella.
    El siguiente giro, saltar o un cambio de tamaño la cancela entera.
- Sustituye los `delayedCall` sueltos de la presentación de premios, el big win y las free
  spins (`ANALISIS_SLOT.md` §3.5, puntos 3 y 4). Con esto se arregla además que el siguiente
  free spin corte la celebración y que en escritorio las free spins se queden paradas.
- **Saldo:** descontar la apuesta al girar y sumar el premio al terminar el contador.

### F4. Reproductor de cinemáticas y gran premio

- **Contrato con el panel (F2):** un momento se reproduce en video solo si existen TODAS sus
  partes no opcionales para el códec y la orientación que elige el navegador (con `any` como
  comodín de orientación). Si falta una, se usa la cinemática por código. Es lo que anuncian los
  avisos del panel ("falta la versión HEVC: en iPhone se usará la animación por código").
- `CinematicPlayer` (`frontend/src/game/fx/cinematic.ts`):
  - `prepare(moment)` crea los elementos `<video muted playsinline preload="auto">` en
    segundo plano, después de que cargue el juego. Nunca en la carga inicial.
  - `play(moment, { onLoop, onDone })` ejecuta intro → loop (mientras la escena lo pida) →
    outro.
  - `skip()` salta a la salida.
  - Si a los 300 ms el video no está listo, devuelve `false` y la escena usa la cinemática
    por código.
  - Como mucho 2 videos decodificándose a la vez. El fondo base se pausa debajo de una
    celebración.
  - Con `prefers-reduced-motion`, sin videos.
- **Gran premio escalonado** (con y sin video):
  1. El contador sube con aceleración.
  2. Al cruzar 15×, 30× y 60× la apuesta (`WIN_TIERS`, `CONFIG_MOBILE.winTiers`) pasa de
     BIG a MEGA a SUPER: con video, la salida de un nivel encadena la entrada del siguiente;
     sin video, cambian el título, la intensidad de los rayos, la lluvia de monedas y el
     *shake*.
  3. Un toque o ESPACIO salta al importe final y luego cierra.
  4. Los umbrales están duplicados en 3 sitios (`ANALISIS_SLOT.md` §1.5): unificarlos aquí.
- **Cinemática por código** (alternativa sin video):
  - Monedas que giran en 3D (escalado en X).
  - Rayos rotando y onda expansiva.
  - Bloom y viñeta con `postFX` de Phaser.
  - Golpe de zoom de cámara y destello.
  - Título con entrada elástica.
  - En móvil, medir los FPS y reducir partículas.

### F5. Free spins cinemáticas

- **Entrada:**
  1. Los scatters que dispararon la ronda celebran.
  2. Transición (video `fs_intro` o cortina por código).
  3. Pantalla "X TIRADAS GRATIS" con botón para continuar. En autoplay, continúa sola a los
     3 s.
- **Durante la ronda:** fondo `fs_background` (o la base teñida), contador con progreso y
  aviso visible de *retrigger*.
- **Salida:** transición y "TOTAL GANADO" con contador; se cierra tocando.
- **Reanudar tras recargar:** devolver `feature_state` en `embed/state` y `play/launch`
  (`ANALISIS_SLOT.md` tarea 1.6).

### F6. Aterrizajes y anticipación (pendiente de la fase de rodillos)

- **Al parar cada rodillo:** polvo y chispas, *squash* y sonido. Ya está
  `sfx.reelStop(col)`; faltan las partículas.
- **Aterrizaje de scatter y wild:** golpe de escala, anillo de luz y sonido escalonado 1-2-3
  (`sfx.scatterLand` con tono subiendo).
- **Anticipación más visible en escritorio:** borde del panel iluminado en la columna,
  oscurecer las demás, chispas que suben y el video `anticipation` si existe. Hoy el brillo
  apenas se nota en escritorio.

### F7. Pruebas en dispositivos, rendimiento y despliegue

- Medir FPS en un Android de gama media y en un iPhone durante el big win con video, y la
  memoria (cuidado con los GIF de mascota: `ANALISIS_SLOT.md` §5).
- Desplegar con el procedimiento del §5.

## 3. Especificación para el diseñador (para el encargo de Dulce Fiesta)

**Formato técnico de todos los clips:**
- 30 fps constantes y sin audio dentro. Los sonidos se piden aparte, en `.ogg` y `.m4a` a 48 kHz.
- **Con transparencia, dos archivos por clip:**
  - `.webm` VP9 con alfa (`yuva420p`), para Chrome, Firefox y Android.
  - `.mov` HEVC con alfa marcado **`hvc1`** (el servidor rechaza `hev1`), para Safari e iPhone.
    En Mac: Compressor, Final Cut o After Effects con "Preserve Alpha", o
    `avconvert --preset PresetHEVCHighestQualityWithAlpha`.
  - Además, el máster en ProRes 4444 o secuencia PNG.
- **Sin transparencia:** `.mp4` H.264, perfil High, `yuv420p`, con *faststart*.
- **Sin importes dentro:** el número lo dibuja el juego.
- **Títulos** (BIG WIN, MEGA WIN, SUPER WIN, JACKPOT, TIRADAS GRATIS, TOTAL GANADO): en capa
  aparte o como PNG transparente, para poder traducirlos. Si van dentro del video, una versión
  por idioma.
- **Zona central despejada** del 40 % × 20 % del cuadro (432×216 px en 1080×1080) para el contador.
- **Entrada y salida** de 0,5–1,5 s. **Bucle** sin corte visible: el primer y el último
  fotograma deben encajar. BIG → MEGA → SUPER se encadenan (la salida de un nivel da paso a la
  entrada del siguiente).
- Estilo y paleta del pack `DULCEFIESTA/`. Sin personajes ni marcas de terceros (ver la
  advertencia sobre `LOS SIMPSON/` en `ANALISIS_SLOT.md` §5).
- **Límites que aplica el servidor** (`app_game/uploads.py`): 4 MB celebraciones y
  anticipación, 10 MB pantallas completas, como mucho 1920×1080 (o 1080×1920) y 30 s. Lo que se
  pide al diseñador queda por debajo, para que cargue rápido en móvil.

**Lista exacta (34 archivos obligatorios y 4 opcionales):**

| # | Clip (código del panel) | Partes | Medida | Duración | Archivos | Peso pedido / límite |
|---|---|---|---|---|---|---|
| 1 | BIG WIN (`bigwin_big`): estallido de caramelos, rayos y lluvia de dulces | entrada, bucle, salida | 1080×1080, transparente | 0,5–1,5 s / 2–3 s / 0,5–1,5 s | `.webm` + `.mov` por parte (6) | ≤ 2 MB / 4 MB |
| 2 | MEGA WIN (`bigwin_mega`), más intenso | igual | igual | igual | 6 | ≤ 2 MB / 4 MB |
| 3 | SUPER WIN (`bigwin_super`), el más espectacular | igual | igual | igual | 6 | ≤ 2 MB / 4 MB |
| 4 | JACKPOT (`jackpot`) | igual | igual | igual | 6 | ≤ 2 MB / 4 MB |
| 5 | Entrada a free spins (`fs_intro`): cortina u ola de caramelo que acaba en un cuadro limpio | entrada (bucle opcional) | 1920×1080 y 1080×1920 | 2–3 s (bucle 2–3 s) | `.mp4` por medida (2, +2 opcionales) | ≤ 6 MB / 10 MB |
| 6 | Fondo de free spins (`fs_background`) | bucle | 1920×1080 y 1080×1920 | 10–15 s | `.mp4` por medida (2) | ≤ 6 MB / 10 MB |
| 7 | Salida de free spins (`fs_outro`) y fondo del "TOTAL GANADO" | entrada y bucle | 1920×1080 y 1080×1920 | 2 s y 2–3 s | `.mp4` por parte y medida (4) | ≤ 6 MB / 10 MB |
| 8 | Fondo del juego base | bucle | 1920×1080 y 1080×1920 | 10–20 s | `.mp4` por medida (2) | ≤ 6 MB / 10 MB |
| 9 | Opcional: brillo de anticipación de una columna (`anticipation`) | bucle | 360×1080, transparente | 1–2 s | `.webm` + `.mov` (2) | ≤ 1 MB / 4 MB |

Nombres de archivo: `<código>_<parte>.webm|.mov` y `<código>_<parte>_<landscape|portrait>.mp4`
(por ejemplo `bigwin_big_intro.mov`, `fs_background_loop_portrait.mp4`).

Ojo: el fondo base vertical (fila 8) todavía no se puede subir: el casino solo tiene un campo
`background_video` (pendiente de F2).

**No pedir como video:** las animaciones de cada símbolo al ganar (serían 15 videos a la vez).
Pedirlas como spritesheet o Spine, a 384×384 por fotograma, con 24–30 fotogramas en bucle
(lista completa en `ANALISIS_SLOT.md` §6).

## 4. Entorno local para ver los cambios (sin tocar la BD real ni `.env`)

1. **PostgreSQL desechable** en el scratchpad de la sesión:

   ```bash
   initdb -D <scratch>/pgdata -U slot_test -A trust -E UTF8
   pg_ctl -D <scratch>/pgdata -l <scratch>/pg.log -w -o "-p 55432 -c listen_addresses=127.0.0.1 -c unix_socket_directories=''" start
   createdb -h 127.0.0.1 -p 55432 -U slot_test slot_dev
   ```

2. **Ajustes locales** `<scratch>/devenv/anim_settings.py`:

   ```python
   import os
   os.environ["DJANGO_SKIP_DOTENV"] = "1"
   from config.settings.development import *  # noqa
   DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql", "HOST": "127.0.0.1", "PORT": "55432",
                            "USER": "slot_test", "PASSWORD": "", "NAME": "slot_dev"}}
   MEDIA_ROOT = "<scratch>/devmedia"
   ```

3. **Migrar y sembrar el juego:**

   ```bash
   export PYTHONPATH=<scratch>/devenv:. DJANGO_SETTINGS_MODULE=anim_settings
   venv/bin/python manage.py migrate && venv/bin/python manage.py seed_currencies && venv/bin/python manage.py seed_dulce_fiesta
   ```

4. **Sesión del iframe:** con un script de shell de Django, crear un `Operator` DEMO con
   `code="anim-local"`, un `OperatorGame` habilitado para `dulce-fiesta`, llamar a
   `launch_operator_session(..., currency="USD", balance=10_000_000)` e imprimir
   `http://127.0.0.1:5174/embed?t=<make_session_token(gs)>`. El token dura 8 h.

5. **Servidores:**
   - `manage.py runserver 127.0.0.1:8010 --noreload` con los ajustes de arriba.
   - `cd frontend && VITE_API_BASE= npx vite --host 127.0.0.1`. El proxy de Vite manda
     `/api` y `/media` a 8010.

6. **Ver el diseño móvil desde el ordenador:** añadir `&touch=1` a la URL (solo funciona en
   desarrollo). Ojo:
   - Este Chrome reporta `maxTouchPoints=10`, así que con ventanas de menos de 820 px de alto
     sale "gira tu teléfono".
   - El gestor de ventanas no deja redimensionar. Para ver teléfonos, cargar la URL en
     iframes de 390×844 y 360×640 dentro de una página del mismo origen.

7. **Forzar momentos sin depender del azar:** interceptar `fetch` en la página y modificar la
   respuesta de `/embed/spin/`. Solo cambia lo que se dibuja; el servidor no se entera.

   ```js
   window.__origFetch ??= window.fetch;
   window.fetch = async (...a) => { const r = await window.__origFetch(...a);
     if (String(a[0]).includes('/embed/spin/')) { const j = await r.clone().json();
       j.matrix[0][0] = 'SCATTER'; j.matrix[2][1] = 'SCATTER';   // anticipación
       // j.total_win = 60 * j.bet_amount;                       // forzar SUPER WIN visual
       return new Response(JSON.stringify(j), { status: r.status, headers: { 'Content-Type': 'application/json' } }); }
     return r; };
   ```

8. **Tests del backend** contra el PostgreSQL desechable:

   ```bash
   SLOT_TEST_PG_HOST=127.0.0.1 SLOT_TEST_PG_PORT=55432 SLOT_TEST_PG_USER=slot_test PYTHONDONTWRITEBYTECODE=1 venv/bin/python -m pytest -p no:cacheprovider -q
   ```

## 5. Despliegue (servidor `EMAILFIND` → motorprueba.gangabet.mx)

- Copia de seguridad: `sudo -u postgres pg_dump -Fc bufonbet_db > /root/backups/...`.
- **Código:**
  1. En local: `git push emailfind feat/animaciones:refs/heads/deploy/animaciones`.
  2. En el servidor: `git merge --ff-only deploy/animaciones` y borrar la rama.
  3. Antes, comprobar que el servidor no tiene commits propios con
     `git log origin/main..main` en el servidor. Si los tiene, integrarlos en local primero.
- **Migraciones y comandos:** `/usr/local/bin/bufonbet-manage migrate`. Usa el mismo entorno
  que gunicorn sin mostrarlo.
- **Frontend:** `cd frontend && npm ci && npx tsc -b && npx vite build --outDir dist.new`,
  luego `mv dist dist.old && mv dist.new dist`.
- **Reinicio:** `supervisorctl restart bufonbetslots`.
- **No hace falta reiniciar nada en `QuiniGO`:** el casino `BetLV` (dev.gangabet.mx) solo
  carga el juego desde motorprueba.
- **Videos subidos:** van a `/var/www/BufonbetSLOTS/media/themes/video/`, que no está en git.
  Incluirlos en las copias de seguridad de `media/`.
