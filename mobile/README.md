# MovilChat · app Android

Envoltorio [Capacitor](https://capacitorjs.com/) alrededor del frontend web.
La app carga los archivos locales (`https://localhost`) y habla con el backend
por WebSocket seguro.

## Compilar el APK

Requisitos: Node 20+, JDK 21 y Android SDK (platform 37, build-tools 37).

```powershell
cd mobile
npm install

# URL pública del backend (sin barra final)
$env:MC_SERVER = "https://movilchat-xxxx.onrender.com"

node build-www.mjs
npx cap sync android
cd android
.\gradlew.bat assembleDebug
```

APK: `mobile/android/app/build/outputs/apk/debug/app-debug.apk`.

`build-www.mjs` copia `frontend/` a `mobile/www/`, marca la build como nativa
(`window.__MC_APP__`) y sustituye `const DEFAULT_SERVER = "";` por la URL de
`MC_SERVER`. Si el usuario ya guardó otra dirección en el teléfono, se respeta
la suya; el enlace **Servidor:** de la pantalla de inicio permite cambiarla.

## Iconos y splash

```powershell
py generate_assets.py
```

Genera `mipmap-*`, el icono adaptativo, el splash y `assets/`.

## Firma

El APK de depuración va firmado con la clave de depuración de Android y sirve
para instalar directamente (lado a lado con la versión de Play, no). Para
publicar en Play Store hay que crear un keystore y compilar `assembleRelease`.
