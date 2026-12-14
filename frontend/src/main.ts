import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import App from './App.vue'
import router from './router'
import { applyPrimaryColor, getActiveBranding } from './utils/theme'

// 首屏先应用缓存的生效品牌主题色，避免刷新时闪回默认蓝
const cachedBranding = getActiveBranding()
if (cachedBranding) applyPrimaryColor(cachedBranding.primary_color)

const app = createApp(App)
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}
app.use(createPinia()).use(router).use(ElementPlus)
app.mount('#app')
