const { getDefaultConfig } = require('expo/metro-config')
const { realpathSync } = require('node:fs')
const { join } = require('node:path')

const config = getDefaultConfig(__dirname)
// Local development may share an installed dependency tree via a symlink.
const modules = join(__dirname, 'node_modules')
const target = realpathSync(modules)
if (target !== modules) config.watchFolders = [...config.watchFolders, target]
module.exports = config
