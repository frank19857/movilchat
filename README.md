# MovilChat

**En línea:** <https://movilchat.onrender.com>

Chat privado **entre dos personas**, con **cuenta de usuario y contraseña**,
mensajes en tiempo real por **WebSocket** e interfaz estilo WhatsApp.
Funciona en el navegador y como **app Android (APK)**.

## Funciones

- Registro e inicio de sesión con **usuario y contraseña** (contraseñas cifradas con PBKDF2).
- Busca a una persona por su **@usuario** y abre un chat privado.
- Mensajes al instante por WebSocket (WSS cifrado en producción).
- Historial guardado en base de datos (no se pierde al reiniciar).
- **✓ / ✓✓ azul**: enviado y leído.
- **“escribiendo…”**, en línea y última vez.
- Varias pestañas o dispositivos con la misma cuenta.
- Interfaz en español, pensada para móvil y escritorio.
- Instalable como PWA o como APK.

## App Android (APK)

**Descarga directa:**
<https://github.com/frank19857/movilchat/releases/latest>

El APK ya trae configurada la URL `https://movilchat.onrender.com`, así que se
conecta solo al abrirlo (no hay que escribir ninguna dirección).

La carpeta `mobile/` contiene el proyecto Capacitor. Para compilar:

```powershell
cd mobile
$env:MC_SERVER = "https://movilchat.onrender.com"
node build-www.mjs
npx cap sync android
cd android
.\gradlew.bat assembleDebug
```

El APK queda en `mobile/android/app/build/outputs/apk/debug/app-debug.apk`.

## Cómo se usa

1. Abre la web o la app y pulsa **Crear cuenta**.
2. Elige un usuario (3–20 caracteres) y una contraseña (mínimo 6).
3. Pulsa **Nuevo chat**, busca a la otra persona por su usuario y abre el chat.
4. También puedes copiar tu usuario (`@tu_usuario`) y pasárselo a la otra persona.

No hay códigos de sala: cada cuenta tiene su lista de chats, como en WhatsApp.

## Ejecutar en local

```powershell
py -m pip install -r requirements.txt
py serve.py --port 8000
```

Abre <http://localhost:8000>. La base de datos local es SQLite
(`data/movilchat.db`) y se crea sola.

Para probar con dos personas en el mismo ordenador, usa dos orígenes distintos
(`localhost` y `127.0.0.1`) porque `localStorage` es por origen.

## Pruebas

```powershell
py -m pytest tests -q
```

Cubren registro, login, sesiones, búsqueda de usuarios, creación de chats,
mensajes, no leídos, confirmaciones de leído, presencia y permisos.

## Despliegue

El archivo `render.yaml` crea:

- un servicio web Docker en el plan gratis, y
- una base de datos PostgreSQL gratis conectada por `DATABASE_URL`.

Cada `push` a `main` vuelve a desplegar automáticamente.

### Variables de entorno

| Variable | Uso |
| --- | --- |
| `DATABASE_URL` | PostgreSQL. Si falta, usa SQLite en `data/movilchat.db`. |
| `DATA_DIR` | Carpeta de la SQLite local (opcional). |
| `PORT` | Puerto del servidor (Render lo pone solo). |

> **Importante:** la base de datos PostgreSQL del plan gratis de Render
> **caduca a los 30 días** (luego hay 14 días de gracia antes de borrarse).
> Para que las cuentas duren más, cambia `DATABASE_URL` por la de un
> PostgreSQL gratis sin caducidad (por ejemplo Neon o Supabase) o sube la
> base de datos a un plan de pago. La app no necesita cambios: solo la URL.

### Plan gratis de Render

Si nadie entra durante unos 15 minutos, el servicio se duerme. La primera
conexión puede tardar 30–60 segundos; después va normal. Las cuentas y los
mensajes están en PostgreSQL, así que no se pierden al dormir o reiniciar
(mientras la base de datos siga activa).

## Estructura

```
backend/
  main.py       API REST + WebSocket + presencia
  db.py         SQLAlchemy (SQLite / PostgreSQL)
  security.py   hash de contraseñas y tokens
frontend/
  index.html    pantallas de acceso y chat
  static/app.js cliente (WebSocket, chats, recibos)
  static/styles.css
mobile/         proyecto Capacitor para Android
tests/          pruebas del backend
```

## Protocolo (resumen)

REST (con `Authorization: Bearer <token>`):

- `POST /api/register` · `POST /api/login` · `POST /api/logout`
- `GET /api/me`
- `GET /api/users?q=...`
- `GET /api/chats` · `POST /api/chats` `{username}`
- `GET /api/chats/{id}/messages` · `POST /api/chats/{id}/read`

WebSocket `/ws?token=...`:

- servidor → cliente: `ready`, `message`, `chat`, `typing`, `read`, `presence`, `error`
- cliente → servidor: `ping`, `send` `{chatId,text}`, `typing` `{chatId,typing}`, `read` `{chatId}`

## Seguridad

- Contraseñas con PBKDF2-SHA256 (210 000 iteraciones y sal aleatoria).
- Sesiones con token aleatorio; se guarda en `localStorage`.
- Solo los dos miembros de un chat pueden leer o escribir en él.
- En producción todo va por HTTPS/WSS.
- Es un proyecto pequeño: para uso real masivo añade verificación de correo,
  límite de intentos, recuperación de contraseña y borrado de cuenta.
