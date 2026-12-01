import type { GeoJSONSourceSpecification, StyleSpecification } from 'maplibre-gl'

type Line = [number, number][]

/** Graticule generated from arithmetic, not hand-typed geography: one line per 5 degrees. */
function graticule(step = 5): GeoJSONSourceSpecification['data'] {
  const lines: Line[] = []
  for (let lng = -180; lng <= 180; lng += step) {
    lines.push([[lng, -80], [lng, 80]])
  }
  for (let lat = -80; lat <= 80; lat += step) {
    lines.push([[-180, lat], [180, lat]])
  }
  return {
    type: 'FeatureCollection',
    features: lines.map((coordinates) => ({
      type: 'Feature',
      properties: {},
      geometry: { type: 'LineString', coordinates }
    }))
  }
}

/**
 * Matte tactical base. Carto's raster basemaps now answer with an "API KEY REQUIRED" tile, so this style
 * uses only keyless sources: OpenFreeMap vector tiles for coastlines (water polygons only, no borders or labels,
 * so no glyph server is needed) plus an inline graticule. If the tile host is unreachable the map stays
 * usable on the background and graticule alone.
 */
export const DARK_STYLE: StyleSpecification = {
  version: 8,
  sources: {
    openfreemap: {
      type: 'vector',
      url: 'https://tiles.openfreemap.org/planet',
      attribution:
        '<a href="https://openfreemap.org" target="_blank" rel="noreferrer">OpenFreeMap</a> ' +
        '&copy; <a href="https://www.openmaptiles.org/" target="_blank" rel="noreferrer">OpenMapTiles</a> ' +
        'data from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a>'
    },
    graticule: { type: 'geojson', data: graticule() }
  },
  layers: [
    { id: 'land', type: 'background', paint: { 'background-color': '#171a20' } },
    {
      id: 'water',
      type: 'fill',
      source: 'openfreemap',
      'source-layer': 'water',
      paint: { 'fill-color': '#0b0c0e' }
    },
    {
      id: 'graticule',
      type: 'line',
      source: 'graticule',
      paint: { 'line-color': '#242830', 'line-width': 1 }
    }
  ]
}
