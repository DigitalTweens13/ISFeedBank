import { build } from 'esbuild'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
await mkdir('dist/mobile', { recursive: true })
const html = await readFile('mobile/preview.html', 'utf8')
await writeFile('dist/mobile/index.html', html)
await build({
  entryPoints: ['mobile/preview.web.tsx'],
  bundle: true,
  loader: { '.png': 'dataurl' },
  minify: true,
  jsx: 'automatic',
  platform: 'browser',
  format: 'iife',
  outfile: 'dist/mobile/app.js',
  alias: { 'react-native': resolve('mobile/node_modules/react-native-web') },
  resolveExtensions: ['.web.tsx', '.web.ts', '.web.js', '.ts', '.tsx', '.js', '.json'],
  define: {
    'process.env.EXPO_PUBLIC_ISFEED_API': '""',
    'process.env.NODE_ENV': '"production"',
    __DEV__: 'false',
  },
})
