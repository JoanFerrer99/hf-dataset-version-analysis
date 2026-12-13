// Prepara el lloc web estàtic a dist/ (el que publica Vercel): la pàgina i les dades de web/, i el codi de la
// interfície (ui/), que la pàgina executa al navegador amb stlite. Sense dependències: node web/build.mjs
import { cpSync, mkdirSync, readdirSync, rmSync, writeFileSync } from "node:fs"
import { dirname, join, relative } from "node:path"
import { fileURLToPath } from "node:url"

const root = join(dirname(fileURLToPath(import.meta.url)), "..")
const dist = join(root, "dist")
const isApp = (path) => /\.(py|js|css|toml)$/.test(path) && !/(^|\/)(styles|node_modules|__pycache__)\//.test(path)

rmSync(dist, { recursive: true, force: true })
mkdirSync(dist)
cpSync(join(root, "web", "index.html"), join(dist, "index.html"))
cpSync(join(root, "web", "data"), join(dist, "data"), { recursive: true })

// files.json: on ha de ser cada fitxer a l'aplicació -> on és al lloc web (sense carpetes ocultes, com .streamlit/).
const files = {}
for (const entry of readdirSync(join(root, "ui"), { recursive: true, withFileTypes: true })) {
  const path = relative(root, join(entry.parentPath ?? entry.path, entry.name)).replaceAll("\\", "/")
  if (!entry.isFile() || !isApp(path)) continue
  files[path] = path.replaceAll("/.", "/")
  cpSync(join(root, path), join(dist, files[path]))
}
writeFileSync(join(dist, "files.json"), JSON.stringify(files, null, 2))
console.log(`dist/: ${Object.keys(files).length} files of the app`)
