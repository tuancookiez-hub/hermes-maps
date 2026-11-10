// Regenerates src/data/land.json, the offline world outline, from Natural Earth 1:110m land
// (public domain, packaged by world-atlas). Coordinates are rounded to keep the bundle small.
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { feature } from 'topojson-client'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const topology = JSON.parse(readFileSync(join(root, 'node_modules', 'world-atlas', 'land-110m.json'), 'utf8'))
const land = feature(topology, topology.objects.land)
const text = JSON.stringify(land, (_, value) => (typeof value === 'number' ? Math.round(value * 100) / 100 : value))
writeFileSync(join(root, 'src', 'data', 'land.json'), text)
console.log(`wrote land.json (${(text.length / 1024).toFixed(0)} KiB)`)
