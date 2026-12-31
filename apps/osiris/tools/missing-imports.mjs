import { readdirSync, readFileSync, existsSync, writeFileSync } from 'node:fs';
import { join, dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

/* The web app was imported with 183 of its own modules missing, which is why six
   test files fail at import time. Nobody can restore them from the repository
   alone, so this tool makes the hole countable and the ratchet test keeps it from
   growing: adding an import of a file that does not exist is how it got this big. */

const root = fileURLToPath(new URL('../src/', import.meta.url));
const SUFFIXES = ['', '.ts', '.tsx', '.js', '.mjs', '/index.ts', '/index.tsx'];
const IMPORT = /(?:from|import)\s+['"]([^'"]+)['"]/g;

function* sources(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) yield* sources(path);
    else if (/\.(ts|tsx)$/.test(entry.name)) yield path;
  }
}

export function missingImports(srcRoot = root) {
  const missing = new Map();
  for (const file of sources(srcRoot)) {
    const text = readFileSync(file, 'utf8');
    for (const match of text.matchAll(IMPORT)) {
      const spec = match[1];
      let base;
      if (spec.startsWith('.')) base = resolve(dirname(file), spec);
      else if (spec.startsWith('@/')) base = join(srcRoot, spec.slice(2));
      else continue;
      if (!SUFFIXES.some(suffix => existsSync(base + suffix))) {
        if (!missing.has(spec)) missing.set(spec, []);
        missing.get(spec).push(file.replace(`${srcRoot}/`, ''));
      }
    }
  }
  return [...missing.entries()]
    .map(([spec, files]) => ({ spec, files: files.sort() }))
    .sort((a, b) => a.spec.localeCompare(b.spec));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const rows = missingImports();
  if (process.argv.includes('--write')) {
    // The snapshot the ratchet test compares against; regenerate when a module
    // is restored so the ceiling follows the tree down.
    writeFileSync(fileURLToPath(new URL('./missing-imports.json', import.meta.url)),
      `${JSON.stringify(rows.map(row => row.spec), null, 2)}\n`);
    console.log(`wrote snapshot with ${rows.length} missing modules`);
    process.exit(0);
  } else {
    for (const row of rows) console.log(`${row.spec}  <-  ${row.files.slice(0, 3).join(', ')}`);
    console.log(`missing modules: ${rows.length}`);
  }
  process.exit(rows.length === 0 ? 0 : 1);
}
