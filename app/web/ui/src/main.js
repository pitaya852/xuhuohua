import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
// Element Plus 的深色变量：下拉面板、弹层这些组件内部色只能靠它自己翻深，
// 我们的令牌管不到它的 --el-* 变量。
import 'element-plus/theme-chalk/dark/css-vars.css'
import App from './App.vue'
import './styles/theme.css'
// 用仓库根 app/logo.png 作窗口图标。Chromium 的 --app= 窗口把页面 favicon
// 同时用作任务栏图标与标题栏图标；Vite 会把它内联成 data URI（singlefile）。
import logoUrl from '../../../logo.png'

const favicon = document.createElement('link')
favicon.rel = 'icon'
favicon.type = 'image/png'
favicon.href = logoUrl
document.head.appendChild(favicon)

// 跟随 macOS 系统外观：系统切深浅色时窗口标题栏会立刻变，页面必须同步跟上，
// 否则就是「深色标题栏压着浅色内容」那种一眼假的观感。
const darkQuery = window.matchMedia('(prefers-color-scheme: dark)')
const syncAppearance = () =>
  document.documentElement.classList.toggle('dark', darkQuery.matches)
syncAppearance()
darkQuery.addEventListener('change', syncAppearance)

createApp(App).use(ElementPlus).mount('#app')
