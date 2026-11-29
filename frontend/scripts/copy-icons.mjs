import { cpSync, existsSync, mkdirSync, rmSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const rootDir = resolve(__dirname, '..');
const sourceDir = resolve(rootDir, 'node_modules/@gov-design-system-ce/icons/lib');
const fallbackSourceDir = resolve(rootDir, 'node_modules/@gov-design-system-ce/icons');
const targetDir = resolve(rootDir, 'public/assets/icons');

const iconSubdirs = ['components', 'complex', 'colored'];

const resolvedSource = iconSubdirs.some((d) => existsSync(resolve(sourceDir, d)))
  ? sourceDir
  : fallbackSourceDir;

mkdirSync(targetDir, { recursive: true });

let copiedAny = false;
for (const subdir of iconSubdirs) {
  const from = resolve(resolvedSource, subdir);
  const to = resolve(targetDir, subdir);
  if (existsSync(from)) {
    rmSync(to, { recursive: true, force: true });
    cpSync(from, to, { recursive: true });
    copiedAny = true;
  }
}

if (!copiedAny) {
  console.warn(
    `[copy-icons] Expected icon subdirectories (${iconSubdirs.join(', ')}) were not found in ${resolvedSource}.`
  );
} else {
  console.log(`[copy-icons] Copied gov.cz icons from ${resolvedSource} to ${targetDir}`);
}
