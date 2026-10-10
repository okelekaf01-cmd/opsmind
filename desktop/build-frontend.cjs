'use strict';

const { spawnSync } = require('node:child_process');
const { existsSync } = require('node:fs');
const path = require('node:path');

const frontend = path.resolve(__dirname, '../frontend');
const next = path.join(frontend, 'node_modules/next/dist/bin/next');
if (!existsSync(next)) {
  console.error('Frontend dependencies are missing. Install the locked frontend dependencies first.');
  process.exit(1);
}
const result = spawnSync(process.execPath, [next, 'build'], {
  cwd: frontend,
  env: {
    ...process.env,
    OPSMIND_DESKTOP: '1',
    OPSMIND_API_ORIGIN: 'http://127.0.0.1:8001',
    // Desktop always uses its same-origin proxy, not a cached remote API base.
    NEXT_PUBLIC_API_BASE: '',
  },
  stdio: 'inherit',
  windowsHide: true,
});
if (result.error) console.error('Frontend build could not start:', result.error.message);
process.exit(result.status ?? 1);
