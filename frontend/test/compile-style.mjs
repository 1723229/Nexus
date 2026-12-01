import fs from 'node:fs';
import path from 'node:path';
import postcss from 'postcss';
import tailwindcss from '@tailwindcss/postcss';

const file = process.argv[2];
if (!file) {
  throw new Error('compile-style.mjs requires a stylesheet path');
}

const stylesheet = fs
  .readFileSync(file, 'utf8')
  .replace(
    "@import 'tailwindcss';",
    "@import 'tailwindcss' source(none);\n@source inline('font-mono font-sans');",
  );

const compiled = await postcss([tailwindcss({ base: path.dirname(file) })]).process(stylesheet, {
  from: file,
});

process.stdout.write(compiled.css);
