// Copia el frontend web a www/ y marca el build como app nativa.
import { cp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const source = resolve(here, "..", "frontend");
const out = resolve(here, "www");

await rm(out, { recursive: true, force: true });
await mkdir(out, { recursive: true });

await cp(join(source, "index.html"), join(out, "index.html"));
await cp(join(source, "static"), join(out, "static"), { recursive: true });
await cp(
  join(source, "static", "manifest.webmanifest"),
  join(out, "manifest.webmanifest")
);

const indexPath = join(out, "index.html");
const html = await readFile(indexPath, "utf8");
const marker = '<script src="/static/app.js" defer></script>';
if (!html.includes(marker)) {
  throw new Error("No se encontro el script de app.js en index.html");
}
await writeFile(
  indexPath,
  html.replace(
    marker,
    '<script>window.__MC_APP__ = true;</script>\n  ' + marker
  ),
  "utf8"
);

// Servidor por defecto del APK: MC_SERVER=https://mi-chat.onrender.com
const server = (process.env.MC_SERVER || "").trim().replace(/\/+$/, "");
if (server) {
  const appPath = join(out, "static", "app.js");
  let js = await readFile(appPath, "utf8");
  const slot = 'const DEFAULT_SERVER = "";';
  if (!js.includes(slot)) {
    throw new Error("No se encontro DEFAULT_SERVER en app.js");
  }
  js = js.replace(slot, `const DEFAULT_SERVER = ${JSON.stringify(server)};`);
  await writeFile(appPath, js, "utf8");
  console.log(`Servidor por defecto: ${server}`);
}

console.log("www/ listo (build nativo)");
