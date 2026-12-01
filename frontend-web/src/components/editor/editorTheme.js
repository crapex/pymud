import { EditorView } from '@codemirror/view'
import { HighlightStyle, StreamLanguage, syntaxHighlighting } from '@codemirror/language'
import { tags } from '@lezer/highlight'
import { python } from '@codemirror/lang-python'
import { javascript } from '@codemirror/lang-javascript'
import { json } from '@codemirror/lang-json'
import { html } from '@codemirror/lang-html'
import { css } from '@codemirror/lang-css'
import { markdown } from '@codemirror/lang-markdown'
import { yaml } from '@codemirror/lang-yaml'
import { sql } from '@codemirror/lang-sql'
import { shell } from '@codemirror/legacy-modes/mode/shell'
import { toml } from '@codemirror/legacy-modes/mode/toml'

export const themeColors = {
  background: '#1e1e1e', foreground: '#d4d4d4', keyword: '#569cd6',
  string: '#ce9178', number: '#b5cea8', comment: '#6a9955',
  function: '#dcdcaa', type: '#4ec9b0', variable: '#9cdcfe', constant: '#4fc1ff',
}
export const editorTheme = [
  EditorView.theme({
    '&': { height: '100%', color: themeColors.foreground, backgroundColor: themeColors.background },
    '.cm-scroller': { fontFamily: 'var(--font-mono)', overflow: 'auto' },
    '.cm-content': { caretColor: '#d4d4d4' },
    '.cm-cursor, .cm-dropCursor': { borderLeftColor: '#d4d4d4' },
    '.cm-gutters': { backgroundColor: '#1e1e1e', color: '#858585', borderRight: '1px solid #3c3c3c' },
    '.cm-activeLine, .cm-activeLineGutter': { backgroundColor: '#ffffff08' },
    '&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection': { backgroundColor: '#264f78' },
    '.cm-panels': { color: '#d4d4d4', backgroundColor: '#252526' },
    '.cm-searchMatch': { backgroundColor: '#613315' },
    '.cm-searchMatch.cm-searchMatch-selected': { backgroundColor: '#9b580080' },
  }, { dark: true }),
  syntaxHighlighting(HighlightStyle.define([
    { tag: tags.keyword, color: themeColors.keyword },
    { tag: tags.string, color: themeColors.string },
    { tag: tags.number, color: themeColors.number },
    { tag: tags.comment, color: themeColors.comment },
    { tag: tags.function(tags.variableName), color: themeColors.function },
    { tag: [tags.typeName, tags.className], color: themeColors.type },
    { tag: tags.variableName, color: themeColors.variable },
    { tag: [tags.constant(tags.number), tags.constant(tags.variableName), tags.bool, tags.null], color: themeColors.constant },
  ])),
]

export function languageFor(path) {
  const ext = path.split('.').pop().toLowerCase()
  switch (ext) {
    case 'py': return { name: 'Python', extension: python() }
    case 'js': case 'jsx': case 'ts': case 'tsx':
      return { name: 'JavaScript' + (ext.startsWith('ts') ? ' / TypeScript' : ''), extension: javascript({ jsx: ext.endsWith('x'), typescript: ext.startsWith('ts') }) }
    case 'json': return { name: 'JSON', extension: json() }
    case 'html': case 'htm': case 'xml': case 'svg': return { name: 'HTML', extension: html() }
    case 'css': case 'scss': case 'less': return { name: 'CSS', extension: css() }
    case 'md': return { name: 'Markdown', extension: markdown() }
    case 'yaml': case 'yml': return { name: 'YAML', extension: yaml() }
    case 'sql': return { name: 'SQL', extension: sql() }
    case 'sh': case 'bash': return { name: 'Shell', extension: StreamLanguage.define(shell) }
    case 'toml': return { name: 'TOML', extension: StreamLanguage.define(toml) }
    default: return { name: '纯文本', extension: null }
  }
}
