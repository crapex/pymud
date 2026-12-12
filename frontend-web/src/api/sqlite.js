import { fetchJSON } from './client.js'

const root = '/api/v1/sqlite'
const ZH = { headers: { 'Accept-Language': 'zh-CN' } }

export const fetchTables = path =>
  fetchJSON(`${root}/tables?path=${encodeURIComponent(path)}`, ZH)

export const fetchRows = (path, table, { limit = 100, offset = 0, order, filter } = {}) => {
  const params = new URLSearchParams({ path, table, limit: String(limit), offset: String(offset) })
  if (order) params.set('order', order)
  if (filter) params.set('filter', filter)
  return fetchJSON(`${root}/rows?${params.toString()}`, ZH)
}

export const updateCell = (path, table, key, column, value) =>
  fetchJSON(`${root}/cell`, { ...ZH, method: 'PUT', body: { path, table, key, column, value } })

export const insertRow = (path, table, values) =>
  fetchJSON(`${root}/row`, { ...ZH, method: 'POST', body: { path, table, values } })

export const deleteRow = (path, table, key) =>
  fetchJSON(`${root}/row`, { ...ZH, method: 'DELETE', body: { path, table, key } })

export const deleteRows = (path, table, keys) =>
  fetchJSON(`${root}/rows`, { ...ZH, method: 'DELETE', body: { path, table, keys } })

export const updateCells = (path, table, keys, column, value) =>
  fetchJSON(`${root}/cells`, { ...ZH, method: 'PUT', body: { path, table, keys, column, value } })
