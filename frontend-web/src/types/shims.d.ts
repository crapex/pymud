// .vue 单文件组件的类型声明。
//
// 为什么需要它：vue-tsc 只处理 tsconfig `include` 覆盖到的 .vue 文件，
// 从 .ts 测试里 import 不在检查范围内的 .vue 时需要通用声明兜底。
declare module '*.vue' {
  import type { DefineComponent } from 'vue'

  const component: DefineComponent<Record<string, unknown>, Record<string, unknown>, unknown>
  export default component
}
