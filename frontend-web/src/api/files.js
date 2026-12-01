import { fetchJSON, fetchForm } from './client.js'

const root = '/api/v1/files'
const ZH = { headers: { 'Accept-Language': 'zh-CN' } }
export const fetchFilesRoot = () => fetchJSON(`${root}/root`, ZH)
export const listFiles = () => fetchJSON(`${root}/list`, ZH)
export const readFile = path => fetchJSON(`${root}/content?path=${encodeURIComponent(path)}`, ZH)
export const saveFile = (path, content) => fetchJSON(`${root}/content`, { ...ZH, method: 'PUT', body: { path, content } })
export const deleteFile = path => fetchJSON(`${root}/content?path=${encodeURIComponent(path)}`, { ...ZH, method: 'DELETE' })
export const renameFile = (from, to) => fetchJSON(`${root}/rename`, { ...ZH, method: 'POST', body: { from, to } })
export const lockFile = path => fetchJSON(`${root}/lock`, { ...ZH, method: 'POST', body: { path } })
export const unlockFile = (path, opts = {}) => fetchJSON(`${root}/unlock`, { ...ZH, method: 'POST', body: { path }, ...opts })
export function uploadFile(path, content) {
  const form = new FormData()
  form.append('file', new Blob([content], { type: 'text/plain' }), path.split('/').pop())
  form.append('path', path)
  return fetchForm(`${root}/upload`, form, ZH)
}
