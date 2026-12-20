import { build } from 'esbuild'
import { cp } from 'node:fs/promises'
await cp('public', 'dist', { recursive: true })
await build({
  entryPoints: ['src/main.tsx'],
  target: 'es2022',
  bundle: true,
  format: 'iife',
  jsx: 'automatic',
  outfile: 'dist/app.js',
  minify: true,
  legalComments: 'eof',
  define: { 'process.env.EXPO_PUBLIC_ISFEED_API': '""',  'process.env.NODE_ENV': '"production"' },
})
