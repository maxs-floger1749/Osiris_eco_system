import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
// @ts-expect-error -- plain node tool, no type declarations
import { missingImports } from '../../tools/missing-imports.mjs';

/* The web app arrived with a large share of its own modules absent, so six test
   files cannot even import. Restoring them needs the product spec, not a guess,
   so this is a ratchet rather than a passing grade: `tools/missing-imports.json`
   records exactly which modules are absent today, and any new import of a file
   that does not exist fails here. Regenerate the snapshot with
   `node tools/missing-imports.mjs --write` when a module is restored. */
const snapshot: string[] = JSON.parse(
  readFileSync(new URL('../../tools/missing-imports.json', import.meta.url), 'utf8'),
);

describe('web app import graph', () => {
  const rows = missingImports() as Array<{ spec: string; files: string[] }>;
  const current = new Set(rows.map(row => row.spec));

  it('imports nothing that does not exist beyond the recorded gaps', () => {
    const added = rows.filter(row => !snapshot.includes(row.spec))
      .map(row => `${row.spec} (from ${row.files[0]})`);
    expect(added, `new imports of missing modules: ${added.join(', ')}`).toEqual([]);
  });

  it('records only gaps that are still real', () => {
    const stale = snapshot.filter(spec => !current.has(spec));
    expect(stale, `restored modules still listed: ${stale.join(', ')}`).toEqual([]);
  });
});
