// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {createReadStream} from 'node:fs';
import {cp, mkdir, mkdtemp, readFile, readdir, rename, rm, writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {basename, dirname, isAbsolute, join} from 'node:path';
import {fileURLToPath} from 'node:url';

// Run in an independent copy with the local TGZ installed and the pinned tools on PATH.
const app = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
if (args.length !== 2 || args[0] !== '--tarball' || !isAbsolute(args[1]))
  throw new Error('Usage: node build.mjs --tarball ABSOLUTE_TGZ');
if (Number(process.versions.node.split('.')[0]) < 20) throw new Error('Node 20+ required');
const tarball = args[1];
for (const [tool, version] of [['tsc', 'Version 7.0.2'], ['esbuild', '0.28.2']]) {
  if (execFileSync(tool, ['--version'], {encoding: 'utf8'}).trim() !== version)
    throw new Error(`Expected provisioned ${tool} ${version} on PATH`);
}
const packageName = '@slartie/barry';
const installed = dirname(createRequire(import.meta.url).resolve(`${packageName}/package.json`));
const manifest = JSON.parse(await readFile(join(installed, 'package.json'), 'utf8'));
if (manifest.name !== packageName || !/^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.+-]+)?$/.test(manifest.version))
  throw new Error('Expected the locally installed Barry browser product');

async function digest(path) {
  const hash = createHash('sha256');
  for await (const block of createReadStream(path)) hash.update(block);
  return hash.digest('hex');
}

// Don't name a mutable or different install after the supplied immutable tarball.
async function files(dir, prefix = '') {
  const members = [];
  for (const entry of await readdir(join(dir, prefix), {withFileTypes: true})) {
    const name = join(prefix, entry.name);
    if (entry.isDirectory()) members.push(...await files(dir, name));
    else if (entry.isFile()) members.push(name);
    else throw new Error(`Unexpected package member: ${name}`);
  }
  return members.sort();
}

const scratch = await mkdtemp(join(app, '.barry-build-'));
try {
  const output = join(scratch, 'dist');
  const vendor = `vendor/barry/${manifest.version}-${await digest(tarball)}`;
  execFileSync('tar', ['-xzf', tarball, '-C', scratch], {stdio: 'inherit'});
  const packed = join(scratch, 'package');
  const members = await files(packed);
  if (JSON.stringify(members) !== JSON.stringify(await files(installed)))
    throw new Error('Installed Barry package membership differs from the tarball');
  for (const member of members) {
    if (await digest(join(packed, member)) !== await digest(join(installed, member)))
      throw new Error(`Installed Barry file differs from the tarball: ${member}`);
  }
  execFileSync('tsc', ['--project', 'tsconfig.json', '--noEmit'], {cwd: app, stdio: 'inherit'});
  await mkdir(output);
  const meta = join(scratch, 'esbuild.json');
  execFileSync('esbuild', ['main.ts', '--bundle', '--format=esm', '--platform=browser', '--target=es2022',
    '--entry-names=app-[hash]', `--outdir=${output}`, `--metafile=${meta}`], {cwd: app, stdio: 'inherit'});
  const {outputs, inputs} = JSON.parse(await readFile(meta, 'utf8'));
  if (Object.keys(inputs).some(path => path.includes('node_modules/')))
    throw new Error('Bundle the application, not the Barry runtime');
  const entry = Object.keys(outputs).find(path => outputs[path].entryPoint === 'main.ts');
  if (!entry) throw new Error('No emitted app entry');
  await cp(installed, join(output, vendor), {recursive: true});
  const html = (await readFile(join(app, 'index.html'), 'utf8'))
    .replace('__APP_ENTRY__', basename(entry)).replace('__BARRY_ENTRY__', `${vendor}/index.mjs`);
  await writeFile(join(output, 'index.html'), html);
  await rm(join(app, 'dist'), {recursive: true, force: true});
  await rename(output, join(app, 'dist'));
} finally {
  await rm(scratch, {recursive: true, force: true});
}
