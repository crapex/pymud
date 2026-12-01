import { fetchJSON } from './client.js'

export function fetchConfigValues(keys) {
  return fetchJSON(`/api/v1/pymud/config?keys=${keys.join(',')}`)
}

export function postConfigValues(patch) {
  return fetchJSON('/api/v1/pymud/config', { method: 'POST', body: patch })
}
