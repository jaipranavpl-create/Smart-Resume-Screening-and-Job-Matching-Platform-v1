import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(fileURLToPath(new URL('..', import.meta.url)));
const candidates = process.platform === 'win32'
  ? [resolve(root, '.venv', 'Scripts', 'python.exe'), 'python']
  : [resolve(root, '.venv', 'bin', 'python'), 'python3', 'python'];
const python = candidates.find((candidate) => candidate.includes('/') || candidate.includes('\\') ? existsSync(candidate) : true);
const child = spawn(python, ['-m', 'uvicorn', 'backend.app.main:app', '--reload', '--port', '8000'], { cwd: root, stdio: 'inherit' });
child.on('error', (error) => { console.error(`Could not start API with ${python}: ${error.message}`); process.exitCode = 1; });
child.on('exit', (code) => { process.exitCode = code ?? 1; });
