# Guía de despliegue — Bufonbet

Cómo montar la plataforma en un servidor de producción y dejarla funcionando.

## 1. Arquitectura (qué corre dónde)

```
Navegador del jugador
   │  (iframe del operador → nuestro frontend)
   ▼
[ Nginx ]  ── /            → Frontend React (estático, carpeta dist/)
           ── /api/…       → Gunicorn (Django) por proxy
           ── /media/…     → archivos subidos (assets de casinos)
                              │
                    [ Gunicorn + Django ]
                              │
                    [ PostgreSQL ]   [ Redis ]   (opcional: Celery worker)
```

- **Backend**: Django + DRF servido por **Gunicorn** (WSGI = `config.wsgi`).
- **Frontend**: React + Phaser, se **compila** a estáticos (`npm run build` → `frontend/dist/`) y los sirve Nginx.
- **DB**: PostgreSQL. **Cache/cola**: Redis (para Celery; opcional en MVP).

## 2. Requisitos del servidor

- Ubuntu/Debian o Fedora con: **Python 3.13**, **PostgreSQL 14+**, **Redis**, **Node 20+** (solo para compilar el frontend), **Nginx**, **git**.
- Un **dominio** (o dos subdominios): p.ej. `api.tudominio.com` (backend) y `juegos.tudominio.com` (frontend/iframe).
- **Certificado TLS** (Let's Encrypt / certbot). **HTTPS es obligatorio** para producción (dinero real, tokens de sesión).

## 3. Backend

```bash
git clone git@github.com:JuanDVP0303/bufonbet.git
cd bufonbet
python3.13 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
pip install gunicorn        # ya está en requirements

cp .env.example .env        # y EDITA (ver §5)

export DJANGO_SETTINGS_MODULE=config.settings.production
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser        # cuenta admin de Django
python manage.py create_master          # cuenta MASTER del back office (revisa el comando)
```

Arranca Gunicorn (mejor detrás de systemd):

```bash
gunicorn config.wsgi:application --bind 127.0.0.1:8010 --workers 3
```

**systemd** (`/etc/systemd/system/bufonbet.service`):

```ini
[Service]
User=deploy
WorkingDirectory=/home/deploy/bufonbet
EnvironmentFile=/home/deploy/bufonbet/.env
Environment=DJANGO_SETTINGS_MODULE=config.settings.production
ExecStart=/home/deploy/bufonbet/venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8010 --workers 3
Restart=always

[Install]
WantedBy=multi-user.target
```

## 4. Frontend

```bash
cd frontend
npm ci
# API base = dominio del backend. Si sirves front y api bajo el MISMO dominio con
# nginx enrutando /api, puedes dejar VITE_API_BASE vacío.
echo "VITE_API_BASE=https://api.tudominio.com" > .env.production
npm run build      # genera frontend/dist/
```

Sirve `frontend/dist/` con Nginx (ver §6). Cada vez que cambies el front, recompila.

## 5. Variables de entorno (`.env` del backend) — CRÍTICO

> Con `config.settings.production`, la app **no arranca** si `DJANGO_SECRET_KEY` falta,
> está vacía o es el antiguo valor de ejemplo (`ImproperlyConfigured`). Genera una con
> `python -c 'import secrets; print(secrets.token_urlsafe(64))'`.

```env
DJANGO_SECRET_KEY=<cadena larga y aleatoria — genera una nueva, NO la de dev>
DJANGO_DEBUG=false
DJANGO_ALLOWED_HOSTS=api.tudominio.com,juegos.tudominio.com
DATABASE_URL=postgres://usuario:password@localhost:5432/bufonbet
REDIS_URL=redis://localhost:6379/0
# Caché compartida para los límites de frecuencia (giros por sesión, login, registro).
# Con varios workers de Gunicorn es necesaria: sin ella cada worker cuenta por separado.
CACHE_URL=redis://localhost:6379/1
# Opcionales (valores por defecto): SPIN_THROTTLE_RATE=5/s, LOGIN_IP_THROTTLE_RATE=20/m,
# LOGIN_ACCOUNT_THROTTLE_RATE=5/m, REGISTER_IP_THROTTLE_RATE=10/h.
# Nº de proxies delante de Django (nginx = 1); de ahí sale la IP real del cliente.
DRF_NUM_PROXIES=1

# URL pública del iframe del juego (dominio del frontend + /embed):
EMBED_BASE_URL=https://juegos.tudominio.com/embed

# Orígenes autorizados a llamar la API DESDE EL NAVEGADOR de otro dominio (CORS). El
# iframe del juego llama a la API desde su propio dominio y el operador la llama de
# servidor a servidor: normalmente se deja VACÍO.
DJANGO_CORS_ALLOWED_ORIGINS=

# Admin de Django: apagado en producción (su login no tiene límite de intentos).
# DJANGO_ADMIN_ENABLED=1
# Secretos HMAC de operadores en variables de entorno: solo se leen las que llevan este
# prefijo (el panel enseña el valor resuelto). Por defecto SLOTFORGE_.
# WALLET_SECRET_ENV_PREFIX=SLOTFORGE_
# SOLO en local: deja que la URL de la billetera apunte a 127.0.0.1 / red privada.
# WALLET_ALLOW_PRIVATE_HOSTS=1
# Transición: firma HMAC antigua (sin marca de tiempo) para operadores que aún no
# verifican "t=...,v1=..." (API_INTEGRATION.md §10). Quitar en cuanto migren.
# WALLET_LEGACY_SIGNATURE=1
```

- `DJANGO_DEBUG` **debe** ir en `false`.
- Genera un `SECRET_KEY` nuevo: `python -c "import secrets; print(secrets.token_urlsafe(64))"`.
- `config.settings.production` tampoco arranca sin `DJANGO_ALLOWED_HOSTS` o con `*`.
- Cada operador nuevo que incruste el iframe → añade su dominio a `frame-ancestors` de la
  ruta `/embed` en nginx (§6), no a CORS.
- `python manage.py check --deploy` avisa (`common.W001`) si la caché es de memoria local.
- Si Redis cae, los límites de frecuencia dejan pasar las peticiones y lo registran en el log
  (no se bloquea el juego); los giros siguen protegidos por los bloqueos de la base de datos.

## 6. Nginx (reverse proxy + estáticos + iframe)

La configuración en uso está en `deploy/nginx/`:
- `motorprueba.gangabet.mx.conf` → `/etc/nginx/sites-available/` (enlazado en `sites-enabled/`).
- `bufonbet-security-headers.conf` → `/etc/nginx/snippets/` (HSTS, nosniff,
  Permissions-Policy, COOP). Se incluye en cada `location` que sirve archivos: en nginx, un
  `add_header` dentro de una `location` anula los heredados.

Reglas:
- **Solo `/embed` se puede enmarcar**, y solo desde los casinos autorizados
  (`frame-ancestors 'self' https://dev.gangabet.mx https://gangabet.mx https://*.gangabet.mx`).
  Un operador nuevo → añadir su dominio ahí. Además `Referrer-Policy: no-referrer`, porque
  el token de sesión va en la URL (`?t=`).
- **El resto del SPA** (login, paneles del master y de operadores) no se puede enmarcar:
  `frame-ancestors 'none'` y `X-Frame-Options: DENY` (clickjacking).
- **CSP completa** en el SPA: solo código, estilos, imágenes y conexiones del propio dominio,
  más Google Fonts (`style-src` y `font-src`). Phaser necesita `blob:` y `data:` en
  `img-src`/`media-src`. Si se añade un recurso externo, hay que añadirlo a la política.
- **`/media/`** con `nosniff` y `Content-Security-Policy: default-src 'none'; sandbox`: un
  archivo subido nunca se ejecuta como página.
- `/admin/` no se enruta (y Django lo tiene apagado en producción).
- `/api/` no lleva el snippet: esas cabeceras las pone Django.
- `server_tokens off`; nada en HTTP plano salvo la redirección a HTTPS de certbot.

Después de editar: `nginx -t && systemctl reload nginx`.

## 7. Almacenamiento de `media/` (assets subidos)

`media/` NO está en git. En el servidor:
- Es la carpeta donde se guardan fondos/gifs/símbolos que subes desde el panel del master.
- **Debe persistir** entre despliegues (no la borres al re-desplegar). Ponla fuera del
  árbol de código o en un volumen, y respáldala.
- Para migrar los assets de tu demo local: `rsync -av media/ deploy@servidor:/home/deploy/bufonbet/media/`.
- Alternativa a futuro: S3 / almacenamiento de objetos (django-storages).

## 8. Seamless wallet (dinero real) — si el operador lo usa

- El backend llama por HTTP a la billetera del operador y firma con **HMAC-SHA256**
  (header `X-SlotForge-Signature`, ver `docs/API_INTEGRATION.md` §10 y §4.5).
- El servidor debe **alcanzar por red** la URL de la billetera del operador (firewall/red).
- El **secreto HMAC** se configura por operador (variable de entorno o valor en BD). En
  producción, guárdalo como variable de entorno, no en texto plano en la BD.
- Todo por **HTTPS**.
- **Cron obligatorio** (cada minuto) para no dejar premios ni reembolsos sin entregar:

  ```cron
  * * * * *  cd /home/deploy/bufonbet && DJANGO_SETTINGS_MODULE=config.settings.production venv/bin/python manage.py process_wallet_outbox
  ```

  Reintenta los créditos y reembolsos pendientes (misma `idempotency_key`) y reembolsa los
  débitos huérfanos de peticiones que murieron a medias. Si un movimiento acumula 10+
  intentos, el comando lo avisa: revísalo con el operador.
- Los giros de una sesión se serializan con un lock de sesión de PostgreSQL
  (`pg_advisory_lock`): conecta Django **directo** a PostgreSQL o con un pooler en modo
  *session*, no en modo *transaction* (PgBouncer transaction pooling rompe ese lock).

## 9. RTP y versiones de la matemática

Cada versión de la matemática (`math_version`) se **congela** con su primera tirada: se
guarda una foto inmutable con su SHA-256 (`MathModelSnapshot`) y los giros de esa versión
se juegan siempre desde ella.

- **Cambiar el RTP o la rejilla de un casino ya jugado** (panel del master) abre una
  versión NUEVA (`v1` → `v2`) con su propia configuración de RTP, **sin referencia de
  certificación**, y cierra la anterior. Las tiradas antiguas conservan su versión y se
  pueden reproducir (`python manage.py replay_spin <spin_id>`). El cambio queda en
  `RTPChangeAudit` con el usuario que lo hizo.
- Un casino que aún no se ha jugado se recalibra en el sitio (sigue siendo borrador).
- **Editar la matemática a mano** (admin de Django, scripts) sobre una versión ya jugada
  **no tiene efecto** en el juego: hay que publicarla como versión nueva con
  `python manage.py publish_math_version <slug>`.
- En mercado regulado, cada versión nueva debe certificarse antes de abrirse al público:
  apunta el nº de informe del laboratorio en `RTPConfiguration.certification_reference`.

Casinos anteriores a este cambio: su versión vigente se congela con su primera tirada tras
el despliegue, con la matemática que haya en vivo en ese momento. Las tiradas anteriores
al versionado no tienen foto y no se pueden reproducir.

## 10. Checklist de seguridad

- [ ] `DJANGO_DEBUG=false` y `SECRET_KEY` nuevo y secreto.
- [ ] `.env` **fuera de git** (ya ignorado) y con permisos `600`.
- [ ] HTTPS en frontend y backend (certbot).
- [ ] `DJANGO_ALLOWED_HOSTS` con tus dominios reales.
- [ ] `DJANGO_CORS_ALLOWED_ORIGINS` vacío salvo que un dominio ajeno llame a la API desde
      el navegador.
- [ ] Gunicorn con `DJANGO_SETTINGS_MODULE=config.settings.production` (supervisor).
- [ ] nginx según `deploy/nginx/` (CSP, `frame-ancestors` solo en `/embed`, `/media/` en
      sandbox) y sin sitios en HTTP plano que lleguen a la app.
- [ ] URL de billetera de cada operador: host público (el servidor lo exige) y secreto HMAC
      en una variable `SLOTFORGE_*` del `.env` o literal.
- [ ] Backups automáticos de PostgreSQL (la auditoría de giros es inmutable y encadenada
      por hash: no la toques; respáldala).
- [ ] La tabla `audit_spin_log` es append-only: un trigger de PostgreSQL (migración
      `app_audit.0003`) rechaza UPDATE y DELETE. Ciérrala también con permisos: la app debe
      conectar con un rol que **no** sea dueño de las tablas y sin `TRUNCATE` sobre ella
      (`REVOKE UPDATE, DELETE, TRUNCATE ON audit_spin_log FROM <rol_app>;`). Las migraciones,
      con el rol dueño.
- [ ] Verificación periódica de la auditoría (p. ej. cron diario):
      `python manage.py verify_audit_chain`. Sale con error si un registro fue alterado o
      falta en medio. Guarda **fuera del servidor** el hash de cabeza que imprime: es lo
      único que permite detectar que se borraron los últimos registros.
- [ ] Firewall: solo 80/443 públicos; Postgres/Redis solo local.

## 11. Prueba de humo (que funciona)

1. `https://api.tudominio.com/api/v1/…` responde (login master, listar casinos).
2. Panel del master carga en el frontend, creas/ves un casino, **Simular RTP** da el objetivo.
3. Creas un operador, generas su **API key**, le asignas un juego.
4. Con la API key: `POST /provider/launch/` devuelve `embed_url`; abres esa URL en un iframe
   y el juego carga y **gira** (débito/crédito se reflejan).
5. `POST /provider/free-rounds/` concede tiradas gratis y el jugador las consume sin cobro.
6. La auditoría (`/master/audit/`) registra cada giro.
