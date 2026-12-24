import type { TripPlan, DayPlan, Attraction, Meal, RouteSegment } from '@/types'

/**
 * 重排差异标记
 * - added: 新增(重排前不存在)
 * - removed: 移除(重排后不存在)
 * - changed: 调整(同名但详情/顺序发生变化)
 * - moved: 移动(跨天移动或同天内顺序变化)
 */
export type ChangeKind = 'added' | 'removed' | 'changed' | 'moved'

export interface DayDiff {
  dayIndex: number
  changed: boolean
  descriptionChanged: boolean
  transportationChanged: boolean
  accommodationChanged: boolean
  hotelChanged: boolean
  dateChanged: boolean
  arrivalNoteChanged: boolean
  departureNoteChanged: boolean
  timeSlotsChanged: boolean
  attractions: Record<string, ChangeKind>
  meals: Record<string, ChangeKind>
  routes: Record<string, ChangeKind>
  changeCount: number
}

export interface PlanDiff {
  hasChanges: boolean
  overallSuggestionsChanged: boolean
  budgetChanged: boolean
  cityChanged: boolean
  startDateChanged: boolean
  endDateChanged: boolean
  arrivalTimeChanged: boolean
  departureTimeChanged: boolean
  days: Record<number, DayDiff>
  changedDayIndices: number[]
  totalChangeCount: number
}

export interface DiffOptions {
  /**
   * 仅比较实际行程内容(景点/餐饮/酒店/路线)。
   * 用于 smart / single_day 重排, 忽略 LLM 重写的描述性文本(行程描述、总体建议、日期等)。
   */
  contentOnly?: boolean
}

// ============ 稳定的 key 生成(与 Result.vue 共用) ============

export function attractionDiffKey(name: string): string {
  return name
}

export function mealDiffKey(type: string, name: string): string {
  return `${type}:${name}`
}

export function routeDiffKey(fromName: string, toName: string): string {
  return `${fromName}->${toName}`
}

// ============ 工具函数 ============

function normalize(value: unknown): string {
  return JSON.stringify(value ?? null)
}

function emptyDayDiff(dayIndex: number): DayDiff {
  return {
    dayIndex,
    changed: false,
    descriptionChanged: false,
    transportationChanged: false,
    accommodationChanged: false,
    hotelChanged: false,
    dateChanged: false,
    arrivalNoteChanged: false,
    departureNoteChanged: false,
    timeSlotsChanged: false,
    attractions: {},
    meals: {},
    routes: {},
    changeCount: 0,
  }
}

function markChanged(diff: DayDiff) {
  diff.changed = true
}

function attractionChanged(a: Attraction, b: Attraction): boolean {
  return (
    a.address !== b.address ||
    a.visit_duration !== b.visit_duration ||
    a.description !== b.description ||
    a.category !== b.category ||
    a.rating !== b.rating ||
    a.ticket_price !== b.ticket_price ||
    normalize(a.location) !== normalize(b.location)
  )
}

function mealChanged(a: Meal, b: Meal): boolean {
  return (
    a.name !== b.name ||
    a.address !== b.address ||
    a.description !== b.description ||
    a.estimated_cost !== b.estimated_cost ||
    a.rating !== b.rating ||
    a.price_range !== b.price_range ||
    normalize(a.location) !== normalize(b.location)
  )
}

function routeChanged(a: RouteSegment, b: RouteSegment): boolean {
  return (
    a.route_type !== b.route_type ||
    a.duration !== b.duration ||
    a.distance !== b.distance ||
    a.cost !== b.cost
  )
}

function buildAttractionDayMap(plan: TripPlan): Map<string, number> {
  const map = new Map<string, number>()
  plan.days.forEach((day) => {
    day.attractions.forEach((a) => map.set(a.name, day.day_index))
  })
  return map
}

function countDayChanges(diff: DayDiff): number {
  let count = 0
  if (diff.dateChanged) count++
  if (diff.arrivalNoteChanged) count++
  if (diff.departureNoteChanged) count++
  if (diff.timeSlotsChanged) count++
  if (diff.descriptionChanged) count++
  if (diff.transportationChanged) count++
  if (diff.accommodationChanged) count++
  if (diff.hotelChanged) count++
  count += Object.keys(diff.attractions).length
  count += Object.keys(diff.meals).length
  count += Object.keys(diff.routes).length
  return count
}

/**
 * 对比重排前后的旅行计划, 生成差异标记。
 *
 * @param before 重排前的计划
 * @param after 重排后的计划
 */
export function computePlanDiff(
  before: TripPlan,
  after: TripPlan,
  options: DiffOptions = {}
): PlanDiff {
  const { contentOnly = false } = options

  const diff: PlanDiff = {
    hasChanges: false,
    overallSuggestionsChanged: contentOnly ? false : before.overall_suggestions !== after.overall_suggestions,
    budgetChanged: contentOnly ? false : normalize(before.budget) !== normalize(after.budget),
    cityChanged: contentOnly ? false : before.city !== after.city,
    startDateChanged: contentOnly ? false : before.start_date !== after.start_date,
    endDateChanged: contentOnly ? false : before.end_date !== after.end_date,
    arrivalTimeChanged: contentOnly ? false : before.arrival_time !== after.arrival_time,
    departureTimeChanged: contentOnly ? false : before.departure_time !== after.departure_time,
    days: {},
    changedDayIndices: [],
    totalChangeCount: 0,
  }

  const beforeDays = new Map<number, DayPlan>()
  before.days.forEach((d) => beforeDays.set(d.day_index, d))
  const afterDays = new Map<number, DayPlan>()
  after.days.forEach((d) => afterDays.set(d.day_index, d))

  const beforeAttrDay = buildAttractionDayMap(before)
  const afterAttrDay = buildAttractionDayMap(after)

  // 遍历重排后的每一天(移除的天无需展示, 但计入总变更数)
  after.days.forEach((newDay) => {
    const dayDiff = emptyDayDiff(newDay.day_index)
    const oldDay = beforeDays.get(newDay.day_index)

    if (!oldDay) {
      // 全新的一天: 全部标记为新增
      newDay.attractions.forEach((a) => {
        dayDiff.attractions[attractionDiffKey(a.name)] = 'added'
      })
      newDay.meals.forEach((m) => {
        dayDiff.meals[mealDiffKey(m.type, m.name)] = 'added'
      })
      ;(newDay.routes || []).forEach((r) => {
        dayDiff.routes[routeDiffKey(r.from_name, r.to_name)] = 'added'
      })
      if (!contentOnly) {
        dayDiff.descriptionChanged = true
        dayDiff.transportationChanged = true
        dayDiff.accommodationChanged = true
      }
      dayDiff.hotelChanged = !!newDay.hotel
      dayDiff.changeCount = countDayChanges(dayDiff)
      markChanged(dayDiff)
      diff.days[newDay.day_index] = dayDiff
      return
    }

    // 天级字段(内容优先模式下忽略 LLM 重写的描述性文本)
    if (!contentOnly) {
      if (oldDay.date !== newDay.date) dayDiff.dateChanged = true
      if (oldDay.arrival_note !== newDay.arrival_note) dayDiff.arrivalNoteChanged = true
      if (oldDay.departure_note !== newDay.departure_note) dayDiff.departureNoteChanged = true
      if (normalize(oldDay.time_slots) !== normalize(newDay.time_slots)) dayDiff.timeSlotsChanged = true
      if (oldDay.description !== newDay.description) dayDiff.descriptionChanged = true
      if (oldDay.transportation !== newDay.transportation) dayDiff.transportationChanged = true
      if (oldDay.accommodation !== newDay.accommodation) dayDiff.accommodationChanged = true
    }
    // 酒店属于实际内容, 始终比较
    if (normalize(oldDay.hotel) !== normalize(newDay.hotel)) dayDiff.hotelChanged = true

    // 景点: 移除 / 新增 / 移动 / 调整
    const oldAttrs = new Map(oldDay.attractions.map((a) => [attractionDiffKey(a.name), a]))
    const newAttrKeys = new Set<string>()

    newDay.attractions.forEach((a, idx) => {
      const key = attractionDiffKey(a.name)
      newAttrKeys.add(key)
      const old = oldAttrs.get(key)
      if (!old) {
        dayDiff.attractions[key] = 'added'
        return
      }
      const beforeIdx = beforeAttrDay.get(key)
      const afterIdx = afterAttrDay.get(key)
      if (beforeIdx !== undefined && afterIdx !== undefined && beforeIdx !== afterIdx) {
        dayDiff.attractions[key] = 'moved'
        return
      }
      const oldIdx = oldDay.attractions.findIndex((x) => attractionDiffKey(x.name) === key)
      if (oldIdx !== idx) {
        dayDiff.attractions[key] = 'moved'
        return
      }
      if (attractionChanged(old, a)) {
        dayDiff.attractions[key] = 'changed'
      }
    })

    oldDay.attractions.forEach((a) => {
      const key = attractionDiffKey(a.name)
      if (newAttrKeys.has(key)) return
      // 被移除: 若在其他天重新出现则视为"移动", 否则视为"移除"
      const afterIdx = afterAttrDay.get(key)
      dayDiff.attractions[key] = afterIdx !== undefined ? 'moved' : 'removed'
    })

    // 餐饮: 移除 / 新增 / 调整
    const oldMeals = new Map(oldDay.meals.map((m) => [mealDiffKey(m.type, m.name), m]))
    const newMealKeys = new Set<string>()
    newDay.meals.forEach((m) => {
      const key = mealDiffKey(m.type, m.name)
      newMealKeys.add(key)
      const old = oldMeals.get(key)
      if (!old) {
        dayDiff.meals[key] = 'added'
      } else if (mealChanged(old, m)) {
        dayDiff.meals[key] = 'changed'
      }
    })
    oldDay.meals.forEach((m) => {
      const key = mealDiffKey(m.type, m.name)
      if (!newMealKeys.has(key)) {
        dayDiff.meals[key] = 'removed'
      }
    })

    // 路线: 移除 / 新增 / 调整(按起终点匹配)
    const oldRoutes = new Map(
      (oldDay.routes || []).map((r) => [routeDiffKey(r.from_name, r.to_name), r])
    )
    const newRouteKeys = new Set<string>()
    ;(newDay.routes || []).forEach((r) => {
      const key = routeDiffKey(r.from_name, r.to_name)
      newRouteKeys.add(key)
      const old = oldRoutes.get(key)
      if (!old) {
        dayDiff.routes[key] = 'added'
      } else if (routeChanged(old, r)) {
        dayDiff.routes[key] = 'changed'
      }
    })
    ;(oldDay.routes || []).forEach((r) => {
      const key = routeDiffKey(r.from_name, r.to_name)
      if (!newRouteKeys.has(key)) {
        dayDiff.routes[key] = 'removed'
      }
    })

    dayDiff.changeCount = countDayChanges(dayDiff)
    if (dayDiff.changeCount > 0) {
      markChanged(dayDiff)
    }
    diff.days[newDay.day_index] = dayDiff
  })

  // 汇总
  diff.changedDayIndices = after.days
    .filter((d) => diff.days[d.day_index]?.changed)
    .map((d) => d.day_index)

  diff.totalChangeCount =
    diff.changedDayIndices.reduce((sum, idx) => sum + (diff.days[idx]?.changeCount || 0), 0) +
    (diff.overallSuggestionsChanged ? 1 : 0) +
    (diff.budgetChanged ? 1 : 0) +
    (diff.cityChanged ? 1 : 0) +
    (diff.startDateChanged ? 1 : 0) +
    (diff.endDateChanged ? 1 : 0) +
    (diff.arrivalTimeChanged ? 1 : 0) +
    (diff.departureTimeChanged ? 1 : 0)

  diff.hasChanges = diff.totalChangeCount > 0

  return diff
}
