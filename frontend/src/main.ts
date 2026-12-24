import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import Antd from 'ant-design-vue'
import 'ant-design-vue/dist/reset.css'
import App from './App.vue'
import Home from './views/Home.vue'
import Result from './views/Result.vue'

// 高德 JS API 安全密钥: 必须在任何 AMapLoader.load() 之前设置全局配置, 顺序反了会静默失效。
// 本地开发走"只配安全密钥、不配域名白名单"——高德白名单只接受域名, 不支持 localhost / IP。
const amapSecurityCode = import.meta.env.VITE_AMAP_SECURITY_CODE
if (amapSecurityCode) {
  ;(window as any)._AMapSecurityConfig = { securityJsCode: amapSecurityCode }
} else if (import.meta.env.DEV) {
  console.warn('[AMap] 未配置 VITE_AMAP_SECURITY_CODE, 地图接口可能被拒(INVALID_USER_SCODE)')
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'Home',
      component: Home
    },
    {
      path: '/result',
      name: 'Result',
      component: Result
    }
  ]
})

const app = createApp(App)

app.use(router)
app.use(Antd)

app.mount('#app')

