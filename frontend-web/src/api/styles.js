import { fetchJSON } from './client.js'

export function fetchThemeCatalog() {
  return fetchJSON('/api/v1/pymud/styles/themes')
}
