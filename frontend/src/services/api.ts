import axios from 'axios'
import type { TripFormData, TripPlanResponse, TripPlan, ReplanRequest } from '@/types'

// API 基础地址: 留空 => 使用相对路径(开发时由 Vite 代理 /api -> http://localhost:8000)
// 如需直连后端, 在 .env 中设置 VITE_API_BASE_URL=http://<host>:8000
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? ''

// 进度更新事件
interface ProgressEvent {
  percent: number
  status: string
}

// SSE事件(内部解析用)
interface SSEEvent {
  event: string
  data: string
}

// 解析单个SSE消息块(以空行分隔)
function parseSSEChunk(chunk: string): SSEEvent | null {
  let event = 'message'
  let data = ''

  for (const line of chunk.split('\n')) {
    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      data += line.slice(5).trim()
    }
  }

  if (!data) return null
  return { event, data }
}

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000, // 2分钟超时
  headers: {
    'Content-Type': 'application/json'
  }
})

// 请求拦截器
apiClient.interceptors.request.use(
  (config) => {
    console.log('发送请求:', config.method?.toUpperCase(), config.url)
    return config
  },
  (error) => {
    console.error('请求错误:', error)
    return Promise.reject(error)
  }
)

// 响应拦截器
apiClient.interceptors.response.use(
  (response) => {
    console.log('收到响应:', response.status, response.config.url)
    return response
  },
  (error) => {
    console.error('响应错误:', error.response?.status, error.message)
    return Promise.reject(error)
  }
)

/**
 * 生成旅行计划(非流式, 兼容旧接口)
 */
export async function generateTripPlan(formData: TripFormData): Promise<TripPlanResponse> {
  try {
    const response = await apiClient.post<TripPlanResponse>('/api/trip/plan', formData)
    return response.data
  } catch (error: any) {
    console.error('生成旅行计划失败:', error)
    throw new Error(error.response?.data?.detail || error.message || '生成旅行计划失败')
  }
}

/**
 * 流式生成旅行计划, 通过SSE接收真实进度
 *
 * @param formData 表单数据
 * @param onProgress 进度回调(每次后端推送真实进度时触发)
 * @returns 最终的旅行计划响应
 */
export async function generateTripPlanStream(
  formData: TripFormData,
  onProgress: (progress: ProgressEvent) => void
): Promise<TripPlanResponse> {
  const response = await fetch(`${API_BASE_URL}/api/trip/plan/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(formData)
  })

  if (!response.ok) {
    let detail = '生成旅行计划失败'
    try {
      const err = await response.json()
      detail = err.detail || detail
    } catch { /* ignore */ }
    throw new Error(detail)
  }

  if (!response.body) {
    throw new Error('浏览器不支持流式响应')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })

    // SSE事件以空行分隔
    const chunks = buffer.split('\n\n')
    buffer = chunks.pop() ?? ''

    for (const chunk of chunks) {
      const event = parseSSEChunk(chunk)
      if (!event) continue

      if (event.event === 'progress') {
        const progress: ProgressEvent = JSON.parse(event.data)
        onProgress(progress)
      } else if (event.event === 'complete') {
        const data: TripPlan = JSON.parse(event.data)
        return { success: true, message: '旅行计划生成成功', data }
      } else if (event.event === 'error') {
        const { message: errMsg } = JSON.parse(event.data)
        throw new Error(errMsg || '生成旅行计划失败')
      }
    }
  }

  throw new Error('连接意外中断, 请重试')
}

/**
 * 流式一键重排, 通过SSE接收真实进度
 *
 * @param payload 重排请求(含当前计划、反馈、当前上下文)
 * @param onProgress 进度回调
 * @returns 重排后的旅行计划响应
 */
export async function replanTripStream(
  payload: ReplanRequest,
  onProgress: (progress: ProgressEvent) => void
): Promise<TripPlanResponse> {
  const response = await fetch(`${API_BASE_URL}/api/trip/replan/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  })

  if (!response.ok) {
    let detail = '一键重排失败'
    try {
      const err = await response.json()
      detail = err.detail || detail
    } catch { /* ignore */ }
    throw new Error(detail)
  }

  if (!response.body) {
    throw new Error('浏览器不支持流式响应')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const chunks = buffer.split('\n\n')
    buffer = chunks.pop() ?? ''

    for (const chunk of chunks) {
      const event = parseSSEChunk(chunk)
      if (!event) continue

      if (event.event === 'progress') {
        const progress: ProgressEvent = JSON.parse(event.data)
        onProgress(progress)
      } else if (event.event === 'complete') {
        const data: TripPlan = JSON.parse(event.data)
        return { success: true, message: '行程重排成功', data }
      } else if (event.event === 'error') {
        const { message: errMsg } = JSON.parse(event.data)
        throw new Error(errMsg || '一键重排失败')
      }
    }
  }

  throw new Error('连接意外中断, 请重试')
}

/**
 * 润色/重写每日描述与总体建议(不改动行程结构)
 */
export async function regenerateNarrative(tripPlan: TripPlan): Promise<TripPlanResponse> {
  try {
    const response = await apiClient.post<TripPlanResponse>('/api/trip/regenerate-narrative', { trip_plan: tripPlan })
    return response.data
  } catch (error: any) {
    console.error('润色描述失败:', error)
    throw new Error(error.response?.data?.detail || error.message || '润色描述失败')
  }
}

/**
 * 健康检查
 */
export async function healthCheck(): Promise<any> {
  try {
    const response = await apiClient.get('/health')
    return response.data
  } catch (error: any) {
    console.error('健康检查失败:', error)
    throw new Error(error.message || '健康检查失败')
  }
}

export default apiClient

