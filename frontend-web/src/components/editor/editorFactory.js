import { basicSetup } from 'codemirror'
import { Compartment, EditorState } from '@codemirror/state'
import { EditorView, keymap } from '@codemirror/view'
import { undo, redo, selectAll } from '@codemirror/commands'
import { openSearchPanel } from '@codemirror/search'

export function createEditor({ parent, doc, language, theme, fontSize, onChange, onCursor, onSave, onReload }) {
  const languageConfig = new Compartment()
  const sizeConfig = new Compartment()
  const sizeTheme = size => EditorView.theme({ '&': { fontSize: `${size}px` } })
  const view = new EditorView({
    parent,
    state: EditorState.create({ doc, extensions: [
      keymap.of([
        { key: 'Mod-s', run: () => { onSave(); return true } },
        { key: 'Mod-h', run: openSearchPanel },
        { key: 'Mod-l', run: () => { onReload?.(); return true } },
      ]),
      basicSetup, theme, languageConfig.of(language || []), sizeConfig.of(sizeTheme(fontSize)),
      EditorState.phrases.of({
        'Find': '查找', 'Replace': '替换', 'next': '下一个', 'previous': '上一个',
        'all': '全部', 'replace': '替换', 'replace all': '全部替换', 'close': '关闭',
        'match case': '区分大小写', 'by word': '全字匹配', 'regexp': '正则表达式',
        'Go to line': '跳转到行', 'go': '跳转', 'Selection deleted': '已删除所选内容',
        'No matches found': '未找到匹配项',
      }),
      EditorView.updateListener.of(update => {
        if (update.docChanged) onChange(update.state.doc.toString())
        if (update.selectionSet || update.docChanged) {
          const pos = update.state.selection.main.head
          const line = update.state.doc.lineAt(pos)
          onCursor({ line: line.number, column: pos - line.from + 1 })
        }
      }),
    ] }),
  })
  return {
    destroy: () => view.destroy(),
    configure(extension, size) {
      view.dispatch({ effects: [languageConfig.reconfigure(extension || []), sizeConfig.reconfigure(sizeTheme(size))] })
    },
    focus() { view.requestMeasure(); view.focus() },
    command(action) {
      const commands = { undo, redo, selectAll, find: openSearchPanel, replace: openSearchPanel }
      view.focus()
      return commands[action]?.(view)
    },
  }
}
