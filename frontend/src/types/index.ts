// 类型定义

export interface Location {
  longitude: number
  latitude: number
}

export interface Attraction {
  name: string
  address: string
  location: Location
  visit_duration: number
  description: string
  category?: string
  rating?: number
  image_url?: string
  ticket_price?: number
}

export interface Meal {
  type: 'breakfast' | 'lunch' | 'dinner' | 'snack'
  name: string
  address?: string
  location?: Location
  description?: string
  estimated_cost?: number
  rating?: number
  price_range?: string
  poi_id?: string
}

export interface RouteStep {
  type: 'walking' | 'bus' | 'railway' | string
  name: string
  departure_stop?: string
  arrival_stop?: string
  distance: number
  duration: number
  via_num?: number
  description?: string
}

export interface RouteSegment {
  from_name: string
  to_name: string
  from_address?: string
  to_address?: string
  from_location?: Location
  to_location?: Location
  route_type: 'walking' | 'driving' | 'transit' | 'taxi' | 'arrival' | 'departure' | 'riding'
  distance: number
  duration: number
  cost: number
  description: string
  note?: string
  transfer_details?: string
  steps?: RouteStep[]
}

export interface Hotel {
  name: string
  address: string
  location?: Location
  price_range: string
  rating: string
  distance: string
  type: string
  estimated_cost?: number
}

export interface Budget {
  total_attractions: number
  total_hotels: number
  total_meals: number
  total_transportation: number
  total: number
}

export interface DayPlan {
  date: string
  day_index: number
  description: string
  transportation: string
  accommodation: string
  hotel?: Hotel
  attractions: Attraction[]
  meals: Meal[]
  routes?: RouteSegment[]
  time_slots?: string[]
  arrival_note?: string
  departure_note?: string
}

export interface WeatherInfo {
  date: string
  day_weather: string
  night_weather: string
  day_temp: number
  night_temp: number
  wind_direction: string
  wind_power: string
}

export interface TripPlan {
  city: string
  start_date: string
  end_date: string
  arrival_time?: string
  departure_time?: string
  days: DayPlan[]
  weather_info: WeatherInfo[]
  /** 天气来源: amap(高德确定性预报) / agent(模型生成) / none */
  weather_source?: 'amap' | 'agent' | 'none'
  overall_suggestions: string
  budget?: Budget
  /** 是否发生降级(数据不完整/部分为估算值) */
  degraded?: boolean
  degradation_reason?: string
  /** 面向用户的降级提示 */
  notices?: string[]
}

export interface TripFormData {
  city: string
  start_date: string
  end_date: string
  travel_days: number
  transportation: string
  accommodation: string
  preferences: string[]
  free_text_input: string
  daily_transport_budget?: number
  arrival_time?: string
  departure_time?: string
}

export interface TripPlanResponse {
  success: boolean
  message: string
  data?: TripPlan
}

export interface SegmentChange {
  day_index: number
  from_name: string
  to_name: string
  route_type: 'walking' | 'transit' | 'driving' | 'taxi' | 'riding'
}

export interface ReplanRequest {
  trip_plan: TripPlan
  feedback: string
  current_day_index?: number
  current_location?: string
  current_time?: string
  daily_transport_budget?: number
  mode?: 'smart' | 'edit' | 'single_day'
  segment_changes?: SegmentChange[]
}

