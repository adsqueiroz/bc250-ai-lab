// Build a single, offline, self-contained HTML viewer: node build.mjs
import { build } from 'esbuild';
import { readFileSync, writeFileSync } from 'node:fs';
const res = await build({ entryPoints: ['src/main.js'], bundle: true, minify: true, format: 'iife', write: false, target: 'es2020' });
const js = res.outputFiles[0].text;
const glb = readFileSync('../cad/out/bc250_tower.glb').toString('base64');
const model = readFileSync('../cad/out/model.json', 'utf8');
const html = readFileSync('src/index.template.html', 'utf8')
  .replace('/*MODEL*/', () => model.trim())
  .replace('/*GLB*/', () => glb)
  .replace('/*BUNDLE*/', () => js.replace(/<\/script/gi, '<\\/script'));
writeFileSync('bc250-cooling-3d.html', html);
console.log('wrote bc250-cooling-3d.html', (html.length / 1024).toFixed(0), 'KiB');
