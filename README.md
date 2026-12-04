# MovilChat

**En línea:** <https://movilchat.onrender.com>

Chat privado por **código de 5 caracteres**, en tiempo real con **WebSocket**.
Funciona en el navegador del móvil y del ordenador, y también como **app Android**
(Capacitor). Sin cuentas, sin números de teléfono y sin base de datos: las salas
viven en memoria.

![MovilChat](frontend/static/icons/icon-512.png)

## Qué hace

- **Chat privado de 2 personas**: creas una sala y compartes el código
  (`ABC12`) o el enlace (`https://tu-servidor/?code=ABC12`).
- **Tiempo real**: mensajes al instante por WebSocket, indicador de
  *“está escribiendo…”* y aviso cuando el otro se conecta o desconecta.
- **Reconexión con gracia**: si se apaga la pantalla o cambia la red, al volver
  recuperas la sala y el historial (90 s de margen para no perder la plaza).
- **Historial**: los últimos 200 mensajes quedan disponibles mientras la sala
  siga viva.
- **PWA instalable** en Android/iOS y **APK propio**.
- Interfaz en español, pensada para el móvil, sin dependencias externas.

## Probar en local

```powershell
py -m pip install -r requirements.txt
py serve.py
```

Abre `http://localhost:8000`. Para probar con dos personas en el mismo PC usa
`http://localhost:8000` y `http://127.0.0.1:8000` (son orígenes distintos y
cada uno guarda su propia identidad).

Desde el móvil, en la misma wifi, usa la URL `http://IP-DEL-PC:8000` que
muestra `serve.py` (o escanea su QR).

## Pruebas

```powershell
py -m pip install -r requirements-dev.txt
py -m pytest tests -q
```

## Publicar en internet (Render, gratis)

El repositorio incluye `Dockerfile` y `render.yaml`.

1. Entra en <https://render.com/deploy?repo=https://github.com/frank19857/movilchat>.
2. Inicia sesión con GitHub y pulsa **Apply**.
3. Espera el despliegue y copia la URL, por ejemplo
   `https://movilchat-xxxx.onrender.com`.

También sirve cualquier host que ejecute un proceso Python con WebSockets
(Railway, Fly.io, un VPS…). Debe ser **un solo proceso**, porque las salas están
en memoria.

> En el plan gratis de Render el servicio se duerme tras ~15 minutos sin
> visitas. La primera conexión del día puede tardar 30–50 s.

## App Android (APK)

**Descarga directa:**
<https://github.com/frank19857/movilchat/releases/download/v1.0/MovilChat-1.0.apk>

El APK ya trae configurada la URL `https://movilchat.onrender.com`, así que se
conecta solo al abrirlo (no hay que escribir ninguna dirección).

La carpeta `mobile/` contiene el proyecto Capacitor. Para compilar:

```powershell
cd mobile
npm install
$env:MC_SERVER = "https://movilchat-xxxx.onrender.com"   # URL pública
node build-www.mjs
npx cap sync android
cd android
.\gradlew.bat assembleDebug
```

El APK queda en `mobile/android/app/build/outputs/apk/debug/app-debug.apk`.
Con `MC_SERVER` la app se conecta sola, sin pedir ninguna dirección.

## Cómo funciona por dentro

```
frontend/            interfaz (HTML + CSS + JS, sin frameworks)
  static/app.js      cliente WebSocket, salas, reconexión
  static/sw.js       service worker (PWA)
backend/main.py      FastAPI + WebSocket + gestor de salas en memoria
mobile/              envoltorio Capacitor para Android
serve.py             arranque local con QR
```

Protocolo (JSON por `/ws`):

| Cliente → servidor | Servidor → cliente |
| --- | --- |
| `hello` (id, nombre) | `welcome` |
| `create` | `room` (código, historial) |
| `join` (código) | `message` |
| `send` (texto) | `typing` |
| `typing` (bool) | `peer` (conectado) |
| `leave` | `left` / `error` |
| `ping` | `pong` |

## Límites

- Salas de **2 personas** y 200 mensajes por sala.
- Todo se guarda en memoria: si el servidor se reinicia, las salas se pierden.
- No hay cifrado extremo a extremo; el tráfico va cifrado por HTTPS/WSS.
