<template>
  <div class="result-container">
    <!-- 页面头部 -->
    <div class="page-header">
      <a-button class="back-button" size="large" @click="goBack">
        ← 返回首页
      </a-button>
      <a-space size="middle">
        <!-- 导出按钮 -->
        <a-dropdown v-if="!isEditMode">
          <template #overlay>
            <a-menu>
              <a-menu-item key="image" @click="exportAsImage">
                📷 导出为图片
              </a-menu-item>
              <a-menu-item key="pdf" @click="exportAsPDF">
                📄 导出为PDF
              </a-menu-item>
            </a-menu>
          </template>
          <a-button type="default">
            📥 导出行程 <DownOutlined />
          </a-button>
        </a-dropdown>
      </a-space>
    </div>

    <div v-if="tripPlan" class="content-wrapper">
      <!-- 侧边导航 -->
      <div class="side-nav">
        <a-affix :offset-top="80">
          <a-menu mode="inline" :selected-keys="[activeSection]" @click="scrollToSection">
            <a-menu-item key="overview">
              <span>📋 行程概览</span>
            </a-menu-item>
            <a-menu-item key="budget" v-if="tripPlan.budget">
              <span>💰 预算明细</span>
            </a-menu-item>
            <a-menu-item key="map">
              <span>📍 景点地图</span>
            </a-menu-item>
            <a-menu-item key="replan">
              <span>🔄 一键重排</span>
            </a-menu-item>
            <a-sub-menu key="days" title="📅 每日行程">
              <a-menu-item v-for="(day, index) in tripPlan.days" :key="`day-${index}`">
                第{{ day.day_index + 1 }}天
              </a-menu-item>
            </a-sub-menu>
            <a-menu-item key="weather" v-if="tripPlan.weather_info && tripPlan.weather_info.length > 0">
              <span>🌤️ 天气信息</span>
            </a-menu-item>
          </a-menu>
        </a-affix>
      </div>

      <!-- 主内容区 -->
      <div class="main-content">
        <!-- 重排变更概览 -->
        <div v-if="planDiff && planDiff.hasChanges" class="diff-summary">
          <div class="diff-summary-header">
            <span class="diff-summary-title">🔄 重排变更概览</span>
            <a-button size="small" type="text" @click="clearDiff">✕</a-button>
          </div>
          <div class="diff-summary-body">
            <div class="diff-summary-line">
              <span class="diff-summary-total">共 <b>{{ planDiff.totalChangeCount }}</b> 处变更</span>
              <span class="diff-legend">
                <span class="diff-legend-item diff-legend-added">🟢 新增</span>
                <span class="diff-legend-item diff-legend-removed">🔴 移除</span>
                <span class="diff-legend-item diff-legend-changed">🟠 调整</span>
                <span class="diff-legend-item diff-legend-moved">🟣 移动</span>
              </span>
            </div>
            <div v-if="planDiff.changedDayIndices.length" class="diff-summary-days">
              <span class="diff-summary-days-label">变更涉及:</span>
              <a-tag
                v-for="di in planDiff.changedDayIndices"
                :key="di"
                color="purple"
                class="diff-day-tag"
                @click="scrollToSection({ key: `day-${di}` })"
              >
                第{{ di + 1 }}天
              </a-tag>
            </div>
          </div>
        </div>

        <!-- 顶部信息区:左侧概览+预算,右侧地图 -->
        <div class="top-info-section">
          <!-- 左侧:行程概览和预算明细 -->
          <div class="left-info">
            <!-- 行程概览 -->
            <a-card id="overview" :title="`${tripPlan.city}旅行计划`" :bordered="false" class="overview-card">
              <template #extra>
                <a-tag v-if="tripPlan.weather_source === 'amap'" color="green">天气: 高德预报</a-tag>
                <a-tag v-else-if="tripPlan.weather_source === 'agent'" color="orange">天气: 模型生成</a-tag>
                <a-tag
                  v-if="planDiff && (planDiff.overallSuggestionsChanged || planDiff.startDateChanged || planDiff.endDateChanged || planDiff.arrivalTimeChanged || planDiff.departureTimeChanged)"
                  color="orange"
                >已更新</a-tag>
              </template>
              <!-- 降级必须可见: 后端把「哪些数据是估算/不可用」显式返回, 这里不能吞掉 -->
              <a-alert
                v-if="tripPlan.degraded"
                type="warning"
                show-icon
                class="degradation-alert"
                message="本次结果存在降级: 部分数据为估算值或暂不可用"
              >
                <template #description>
                  <ul class="degradation-list">
                    <li v-for="(notice, index) in tripPlan.notices || []" :key="index">{{ notice }}</li>
                  </ul>
                </template>
              </a-alert>
              <div class="overview-content">
                <div class="info-item">
                  <span class="info-label">📅 日期:</span>
                  <span class="info-value" :class="{ 'diff-highlight-text': planDiff?.startDateChanged || planDiff?.endDateChanged }">
                    {{ tripPlan.start_date }} 至 {{ tripPlan.end_date }}
                  </span>
                </div>
                <div class="info-item" v-if="tripPlan.arrival_time || tripPlan.departure_time">
                  <span class="info-label">🕐 到达/离开:</span>
                  <span class="info-value" :class="{ 'diff-highlight-text': planDiff?.arrivalTimeChanged || planDiff?.departureTimeChanged }">
                    {{ tripPlan.arrival_time ? `到达 ${tripPlan.arrival_time}` : '到达 未填(按全天)' }}
                    ·
                    {{ tripPlan.departure_time ? `离开 ${tripPlan.departure_time}` : '离开 未填(按全天)' }}
                  </span>
                </div>
                <div class="info-item">
                  <div class="info-label-row">
                    <span class="info-label">💡 建议:</span>
                    <a-button size="small" type="link" :loading="narrativeLoading" @click="onRegenerateNarrative">🪄 润色描述</a-button>
                  </div>
                  <span class="info-value" :class="{ 'diff-highlight-text': planDiff?.overallSuggestionsChanged }">
                    {{ tripPlan.overall_suggestions }}
                    <a-tag v-if="planDiff?.overallSuggestionsChanged" color="orange" class="diff-inline-tag">已更新</a-tag>
                  </span>
                </div>
              </div>
            </a-card>

            <!-- 预算明细 -->
            <a-card id="budget" v-if="tripPlan.budget" title="💰 预算明细" :bordered="false" class="budget-card">
              <template #extra>
                <a-tag v-if="planDiff?.budgetChanged" color="orange">已更新</a-tag>
              </template>
              <div class="budget-grid">
                <div class="budget-item">
                  <div class="budget-label">景点门票</div>
                  <div class="budget-value">¥{{ tripPlan.budget.total_attractions }}</div>
                </div>
                <div class="budget-item">
                  <div class="budget-label">酒店住宿</div>
                  <div class="budget-value">¥{{ tripPlan.budget.total_hotels }}</div>
                </div>
                <div class="budget-item">
                  <div class="budget-label">餐饮费用</div>
                  <div class="budget-value">¥{{ tripPlan.budget.total_meals }}</div>
                </div>
                <div class="budget-item">
                  <div class="budget-label">交通费用</div>
                  <div class="budget-value">¥{{ tripPlan.budget.total_transportation }}</div>
                </div>
              </div>
              <div class="budget-total" :class="{ 'diff-highlight-budget': planDiff?.budgetChanged }">
                <span class="total-label">预估总费用</span>
                <span class="total-value">¥{{ tripPlan.budget.total }}</span>
              </div>
            </a-card>
          </div>

          <!-- 右侧:地图 -->
          <div class="right-map">
            <a-card id="map" title="📍 景点地图" :bordered="false" class="map-card">
              <div id="amap-container" style="width: 100%; height: 100%"></div>
            </a-card>
          </div>
        </div>

        <!-- 一键重排 -->
        <a-card id="replan" title="🔄 一键重排" :bordered="false" class="replan-card">
          <div class="replan-panel">
            <div class="replan-intro">
              <template v-if="isEditModeSelected">编辑行程: 点击「开始编辑」后可调整景点顺序、跨天移动/删除景点、切换交通方式。「保存修改」仅本地保存, 点「重新规划」才提交后端重算路线。</template>
              <template v-else>对当前行程不满意? 告诉助手你的新想法, 例如"下午轻松一点"或"下雨了想室内", 系统会基于当前位置和剩余时间重新规划剩余行程。</template>
            </div>

            <div class="replan-mode">
              <span class="replan-label">重排模式:</span>
              <a-radio-group v-model:value="replanMode" option-type="button" button-style="solid">
                <a-radio-button value="smart">智能重排</a-radio-button>
                <a-radio-button value="edit">编辑行程</a-radio-button>
                <a-radio-button value="single_day">只改某天</a-radio-button>
              </a-radio-group>
            </div>

            <div v-if="isEditMode" class="segment-edit-hint-panel">
              👆 在下方「每日行程」中：点击某段交通可切换步行 / 公交 / 打车 / 骑行；点击景点的 ↑ ↓ 调整顺序、🗑️ 删除、或选择「移到」其他天实现跨天调整。调整后先点「保存修改」本地保存，再点「重新规划」提交后端重算路线。
            </div>

            <div v-if="!isEditModeSelected" class="replan-quick">
              <span class="replan-label">快捷反馈:</span>
              <a-space wrap>
                <a-tag
                  v-for="tag in quickFeedbacks"
                  :key="tag"
                  :color="replanFeedback === tag ? 'purple' : 'default'"
                  class="replan-tag"
                  @click="applyQuickFeedback(tag)"
                >
                  {{ tag }}
                </a-tag>
              </a-space>
            </div>

            <a-textarea
              v-if="!isEditModeSelected"
              v-model:value="replanFeedback"
              :rows="2"
              placeholder="请输入你的新反馈, 例如: 下午轻松一点 / 下雨了想室内 / 减少步行..."
              class="replan-textarea"
            />

            <div v-if="!isEditModeSelected" class="replan-context">
              <a-row :gutter="12">
                <a-col :span="6">
                  <div class="replan-field">
                    <div class="replan-field-label">{{ replanMode === 'single_day' ? '指定重排哪一天(必填)' : '当前第几天(可选)' }}</div>
                    <a-select
                      v-model:value="replanDayIndex"
                      :placeholder="replanMode === 'single_day' ? '选择第几天' : '整体重排'"
                      allow-clear
                      style="width: 100%"
                    >
                      <a-select-option
                        v-for="(day, i) in tripPlan.days"
                        :key="i"
                        :value="i"
                      >
                        第{{ day.day_index + 1 }}天
                      </a-select-option>
                    </a-select>
                  </div>
                </a-col>
                <a-col :span="6">
                  <div class="replan-field">
                    <div class="replan-field-label">当前位置(可选)</div>
                    <a-input v-model:value="replanLocation" placeholder="例如: 故宫" />
                  </div>
                </a-col>
                <a-col :span="6">
                  <div class="replan-field">
                    <div class="replan-field-label">当前时间(可选)</div>
                    <a-input v-model:value="replanTime" placeholder="例如: 14:30" />
                  </div>
                </a-col>
                <a-col :span="6">
                  <div class="replan-field">
                    <div class="replan-field-label">每日交通预算(可选)</div>
                    <a-input-number
                      v-model:value="replanBudget"
                      :min="0"
                      :step="10"
                      placeholder="不限"
                      style="width: 100%"
                    >
                      <template #addonAfter>元</template>
                    </a-input-number>
                  </div>
                </a-col>
              </a-row>
            </div>

            <div class="replan-actions">
              <!-- 手动编辑的额外按钮(仅编辑行程模式显示) -->
              <template v-if="isEditModeSelected">
                <a-button
                  v-if="!isEditMode"
                  size="large"
                  @click="startEdit"
                  class="replan-secondary-button"
                >
                  ✏️ 开始编辑
                </a-button>
                <template v-else>
                  <a-button
                    size="large"
                    :disabled="replanLoading"
                    @click="cancelEdit"
                    class="replan-cancel-button"
                  >
                    ❌ 取消
                  </a-button>
                  <a-button
                    size="large"
                    @click="confirmEdit"
                    class="replan-secondary-button"
                  >
                    💾 保存修改
                  </a-button>
                </template>
              </template>

              <!-- 始终可见: 重新规划(提交后端) -->
              <a-button
                type="primary"
                size="large"
                :loading="replanLoading"
                :disabled="!isEditModeSelected && !replanFeedback.trim()"
                @click="handleReplan"
                class="replan-button"
              >
                <template v-if="!replanLoading">🔄 重新规划</template>
                <template v-else>正在重排...</template>
              </a-button>
            </div>

            <div v-if="replanLoading" class="replan-progress">
              <a-progress
                :percent="replanProgress"
                status="active"
                :stroke-color="{ '0%': '#667eea', '100%': '#764ba2' }"
                :stroke-width="10"
              />
              <p class="replan-status">{{ replanStatus }}</p>
            </div>
          </div>
        </a-card>

        <!-- 每日行程:可折叠 -->
        <a-card title="📅 每日行程" :bordered="false" class="days-card">
          <a-collapse v-model:activeKey="activeDays">
            <a-collapse-panel
              v-for="(day, index) in tripPlan.days"
              :key="index"
              :id="`day-${index}`"
              :force-render="true"
            >
              <template #header>
                <div class="day-header">
                  <span class="day-title">第{{ day.day_index + 1 }}天</span>
                  <span class="day-date" :class="{ 'diff-highlight-text': getDayDiff(day.day_index)?.dateChanged }">{{ day.date }}</span>
                  <a-tag v-if="getDayDiff(day.day_index)?.changed" color="purple" class="day-change-tag">🔄 已调整</a-tag>
                  <a-tag v-if="day.arrival_note" color="purple" class="day-note-tag">🚩 {{ day.arrival_note }}</a-tag>
                  <a-tag v-if="day.departure_note" color="orange" class="day-note-tag">🚩 {{ day.departure_note }}</a-tag>
                  <span v-if="day.time_slots && day.time_slots.length" class="day-slots">{{ getSlotsLabel(day.time_slots) }}</span>
                </div>
              </template>

              <!-- 行程基本信息 -->
              <div class="day-info">
                <div class="info-row">
                  <span class="label">📝 行程描述:</span>
                  <span class="value" :class="{ 'diff-highlight-text': getDayDiff(day.day_index)?.descriptionChanged }">
                    {{ day.description }}
                    <a-tag v-if="getDayDiff(day.day_index)?.descriptionChanged" color="orange" class="diff-inline-tag">已更新</a-tag>
                  </span>
                </div>
                <div class="info-row">
                  <span class="label">🚗 交通方式:</span>
                  <span class="value" :class="{ 'diff-highlight-text': getDayDiff(day.day_index)?.transportationChanged }">
                    {{ day.transportation }}
                    <a-tag v-if="getDayDiff(day.day_index)?.transportationChanged" color="orange" class="diff-inline-tag">已更新</a-tag>
                  </span>
                </div>
                <div class="info-row">
                  <span class="label">🏨 住宿:</span>
                  <span class="value" :class="{ 'diff-highlight-text': getDayDiff(day.day_index)?.accommodationChanged }">
                    {{ day.accommodation }}
                    <a-tag v-if="getDayDiff(day.day_index)?.accommodationChanged" color="orange" class="diff-inline-tag">已更新</a-tag>
                  </span>
                </div>
                <div v-if="getRemovedItems(day.day_index).length" class="diff-removed-note">
                  🔴 已移除: {{ getRemovedItems(day.day_index).join('、') }}
                </div>
              </div>

              <!-- 行程时间线(住宿/景点/餐饮/交通整合) -->
              <a-divider orientation="left">🗓️ 行程时间线</a-divider>

              <!-- 无位置餐次提示(如早餐自理) -->
              <div v-if="noLocationMeals(day).length" class="timeline-notes">
                <span class="timeline-note-label">📌 备注餐次</span>
                <span
                  v-for="(m, mi) in noLocationMeals(day)"
                  :key="`note-${mi}`"
                  class="timeline-note-chip"
                >
                  {{ getMealLabel(m.type) }}：{{ m.name }}
                </span>
              </div>

              <div class="timeline">
                <template v-for="item in buildTimeline(day, index > 0 ? tripPlan.days[index - 1] : undefined)" :key="item.key">
                  <!-- 交通段 -->
                  <div
                    v-if="item.type === 'transport'"
                    class="timeline-transport"
                    :class="[
                      `transport-${item.route?.route_type}`,
                      {
                        'transport-editable': isEditMode && isRouteEditable(item.route),
                        'transport-expandable': hasTransportDetails(item.route),
                        'diff-transport-changed': getRouteChange(day.day_index, item.route) === 'changed',
                        'diff-transport-added': getRouteChange(day.day_index, item.route) === 'added'
                      }
                    ]"
                    @click="onTransportClick(day, item)"
                  >
                    <div
                      class="transport-rail"
                      :class="{ dashed: item.route?.route_type === 'arrival' || item.route?.route_type === 'departure' }"
                    ></div>
                    <div class="transport-body">
                      <div class="transport-line">
                        <span class="transport-icon">{{ getTransportIcon(item.route) }}</span>
                        <span class="transport-label">{{ getTransportLabel(item.route) }}</span>
                        <span
                          v-if="getRouteChange(day.day_index, item.route)"
                          class="route-change-tag"
                        >
                          {{ routeChangeText(getRouteChange(day.day_index, item.route)) }}
                        </span>
                        <span
                          v-if="getPendingMode(day.day_index, item.route?.from_name || '', item.route?.to_name || '')"
                          class="route-pending-tag"
                        >
                          待改为{{ getRouteTypeLabel(getPendingMode(day.day_index, item.route?.from_name || '', item.route?.to_name || '')) }}
                        </span>
                        <span
                          v-if="isEditMode && isRouteEditable(item.route)"
                          class="transport-edit-hint"
                        >
                          ✏️ 改交通
                        </span>
                        <span
                          v-if="hasTransportDetails(item.route)"
                          class="transport-toggle"
                          @click.stop="toggleRouteSteps(item.key)"
                        >
                          {{ isRouteExpanded(item.key) ? '▲ 收起' : '▼ 详情' }}
                        </span>
                      </div>

                      <!-- 交通细节(点击展开/收起) -->
                      <div
                        v-if="isRouteExpanded(item.key) && item.route"
                        class="transport-details"
                        @click.stop
                      >
                        <div class="transport-route-line">
                          <span class="transport-stop-name">{{ item.route.from_name }}</span>
                          <span class="transport-route-arrow">→</span>
                          <span class="transport-stop-name">{{ item.route.to_name }}</span>
                        </div>
                        <div v-if="item.route.from_address || item.route.to_address" class="transport-address">
                          📍 {{ item.route.from_address || '起点' }} → {{ item.route.to_address || '终点' }}
                        </div>

                        <!-- 公共交通换乘步骤(与时间线改造前的展示一致) -->
                        <div v-if="item.route.steps && item.route.steps.length" class="route-steps">
                          <div v-for="(step, sIdx) in item.route.steps" :key="sIdx" class="route-step">
                            <span class="step-icon">{{ getStepIcon(step.type) }}</span>
                            <div class="step-body">
                              <div class="step-title">
                                {{ step.type === 'walking' ? '步行' : step.name }}
                                <span v-if="step.departure_stop && step.arrival_stop" class="step-stops">
                                  {{ step.departure_stop }} → {{ step.arrival_stop }}
                                </span>
                                <span v-if="step.via_num" class="step-via">{{ step.via_num }}站</span>
                              </div>
                              <div class="step-meta">
                                {{ formatDistance(step.distance) }} · 约{{ Math.floor(step.duration / 60) }}分钟
                              </div>
                            </div>
                          </div>
                        </div>
                        <div
                          v-else-if="item.route.transfer_details && item.route.route_type !== 'taxi' && item.route.route_type !== 'driving'"
                          class="route-details"
                        >
                          🔁 {{ item.route.transfer_details }}
                        </div>
                      </div>
                    </div>
                  </div>

                  <!-- 停靠点(酒店/景点/餐饮) -->
                  <div
                    v-else
                    class="timeline-stop"
                    :class="[`stop-${item.kind}`, stopDiffClass(day.day_index, item)]"
                    @click="openStopDetail(item)"
                  >
                    <div class="stop-marker">
                      <span class="stop-emoji">{{ getStopIcon(item) }}</span>
                    </div>
                    <div class="stop-content">
                      <div class="stop-title-row">
                        <span class="stop-name">{{ getStopTitle(item) }}</span>
                        <a-tag
                          v-if="item.kind === 'attraction' && getAttractionChange(day.day_index, item.name || '')"
                          :color="changeKindColor(getAttractionChange(day.day_index, item.name || ''))"
                          class="diff-tag"
                        >
                          {{ changeKindLabel(getAttractionChange(day.day_index, item.name || '')) }}
                        </a-tag>
                        <a-tag
                          v-if="item.kind === 'meal' && getMealChange(day.day_index, item.meal)"
                          :color="changeKindColor(getMealChange(day.day_index, item.meal))"
                          class="diff-tag"
                        >
                          {{ changeKindLabel(getMealChange(day.day_index, item.meal)) }}
                        </a-tag>
                        <a-tag
                          v-if="item.kind === 'hotel' && getDayDiff(day.day_index)?.hotelChanged"
                          color="orange"
                          class="diff-tag"
                        >
                          已更新
                        </a-tag>
                        <a-tag v-if="item.kind === 'attraction' && item.attraction?.ticket_price" color="orange" class="stop-tag">
                          ¥{{ item.attraction.ticket_price }}
                        </a-tag>
                        <a-tag v-if="item.kind === 'attraction' && item.attraction?.rating" color="green" class="stop-tag">
                          {{ item.attraction.rating }}⭐
                        </a-tag>
                        <a-tag v-if="item.kind === 'meal' && item.meal?.estimated_cost" color="orange" class="stop-tag">
                          ¥{{ item.meal.estimated_cost }}
                        </a-tag>
                        <a-tag v-if="item.kind === 'meal' && item.meal?.rating" color="green" class="stop-tag">
                          {{ item.meal.rating }}⭐
                        </a-tag>
                      </div>
                      <div class="stop-subtitle">{{ getStopSubtitle(item) }}</div>
                    </div>

                    <span
                      v-if="!isEditMode && (item.attraction || item.meal || item.hotel)"
                      class="stop-chevron"
                    >›</span>

                    <!-- 编辑模式: 景点操作 -->
                    <div
                      v-if="isEditMode && item.kind === 'attraction'"
                      class="stop-edit-actions"
                      @click.stop
                    >
                      <a-button
                        size="small"
                        title="上移"
                        :disabled="(item.stopIndex || 0) === 0"
                        @click="moveAttraction(day.day_index, item.stopIndex || 0, 'up')"
                      >
                        ↑
                      </a-button>
                      <a-button
                        size="small"
                        title="下移"
                        :disabled="(item.stopIndex || 0) === day.attractions.length - 1"
                        @click="moveAttraction(day.day_index, item.stopIndex || 0, 'down')"
                      >
                        ↓
                      </a-button>
                      <a-button
                        size="small"
                        title="移动到其他天/位置"
                        @click="openMoveModal(day.day_index, item.stopIndex || 0)"
                      >
                        ↔️ 移动
                      </a-button>
                      <a-button
                        size="small"
                        danger
                        title="删除"
                        @click="deleteAttraction(day.day_index, item.stopIndex || 0)"
                      >
                        🗑️
                      </a-button>
                    </div>
                  </div>
                </template>
              </div>
            </a-collapse-panel>
          </a-collapse>
        </a-card>

        <a-card id="weather" v-if="tripPlan.weather_info && tripPlan.weather_info.length > 0" title="天气信息" style="margin-top: 20px" :bordered="false">
        <a-list
          :data-source="tripPlan.weather_info"
          :grid="{ gutter: 16, column: 3 }"
        >
          <template #renderItem="{ item }">
            <a-list-item>
              <a-card size="small" class="weather-card">
                <div class="weather-date">{{ item.date }}</div>
                <div class="weather-info-row">
                  <span class="weather-icon">☀️</span>
                  <div>
                    <div class="weather-label">白天</div>
                    <div class="weather-value">{{ item.day_weather }} {{ item.day_temp }}°C</div>
                  </div>
                </div>
                <div class="weather-info-row">
                  <span class="weather-icon">🌙</span>
                  <div>
                    <div class="weather-label">夜间</div>
                    <div class="weather-value">{{ item.night_weather }} {{ item.night_temp }}°C</div>
                  </div>
                </div>
                <div class="weather-wind">
                  💨 {{ item.wind_direction }} {{ item.wind_power }}
                </div>
              </a-card>
            </a-list-item>
          </template>
        </a-list>
        </a-card>
      </div>
    </div>

    <a-empty v-else description="没有找到旅行计划数据">
      <template #image>
        <div style="font-size: 80px;">🗺️</div>
      </template>
      <template #description>
        <span style="color: #999;">暂无旅行计划数据,请先创建行程</span>
      </template>
      <a-button type="primary" @click="goBack">返回首页创建行程</a-button>
    </a-empty>

    <!-- 时间线节点详情弹窗 -->
    <a-modal
      v-model:open="detailModalVisible"
      :title="detailModalTitle"
      :footer="null"
      :width="600"
      @cancel="detailModalVisible = false"
    >
      <div v-if="detailItem" class="stop-detail">
        <!-- 景点详情 -->
        <template v-if="detailItem.kind === 'attraction' && detailItem.attraction">
          <div class="detail-image">
            <img
              :src="getAttractionImage(detailItem.attraction.name, detailItem.stopIndex || 0)"
              :alt="detailItem.attraction.name"
              @error="handleImageError"
            />
          </div>
          <a-descriptions :column="1" size="small" bordered class="detail-descriptions">
            <a-descriptions-item label="类型">{{ detailItem.attraction.category || '景点' }}</a-descriptions-item>
            <a-descriptions-item label="地址">{{ detailItem.attraction.address }}</a-descriptions-item>
            <a-descriptions-item label="建议游览">{{ detailItem.attraction.visit_duration }}分钟</a-descriptions-item>
            <a-descriptions-item label="门票">¥{{ detailItem.attraction.ticket_price || 0 }}</a-descriptions-item>
            <a-descriptions-item v-if="detailItem.attraction.rating" label="评分">{{ detailItem.attraction.rating }}⭐</a-descriptions-item>
            <a-descriptions-item label="简介">{{ detailItem.attraction.description }}</a-descriptions-item>
          </a-descriptions>
        </template>

        <!-- 餐饮详情 -->
        <template v-else-if="detailItem.kind === 'meal' && detailItem.meal">
          <a-descriptions :column="1" size="small" bordered class="detail-descriptions">
            <a-descriptions-item label="餐次">{{ getMealLabel(detailItem.meal.type) }}</a-descriptions-item>
            <a-descriptions-item v-if="detailItem.meal.address" label="地址">{{ detailItem.meal.address }}</a-descriptions-item>
            <a-descriptions-item v-if="detailItem.meal.price_range" label="价格">{{ detailItem.meal.price_range }}</a-descriptions-item>
            <a-descriptions-item label="预估费用">¥{{ detailItem.meal.estimated_cost || 0 }}</a-descriptions-item>
            <a-descriptions-item v-if="detailItem.meal.rating" label="评分">{{ detailItem.meal.rating }}⭐</a-descriptions-item>
            <a-descriptions-item v-if="detailItem.meal.description" label="推荐理由">{{ detailItem.meal.description }}</a-descriptions-item>
          </a-descriptions>
        </template>

        <!-- 酒店详情 -->
        <template v-else-if="detailItem.kind === 'hotel' && detailItem.hotel">
          <a-descriptions :column="1" size="small" bordered class="detail-descriptions">
            <a-descriptions-item label="类型">{{ detailItem.hotel.type || '酒店' }}</a-descriptions-item>
            <a-descriptions-item label="地址">{{ detailItem.hotel.address }}</a-descriptions-item>
            <a-descriptions-item label="价格范围">{{ detailItem.hotel.price_range }}</a-descriptions-item>
            <a-descriptions-item label="评分">{{ detailItem.hotel.rating }}⭐</a-descriptions-item>
            <a-descriptions-item label="距景点">{{ detailItem.hotel.distance }}</a-descriptions-item>
            <a-descriptions-item v-if="detailItem.hotel.estimated_cost" label="预估费用">¥{{ detailItem.hotel.estimated_cost }}/晚</a-descriptions-item>
          </a-descriptions>
        </template>
      </div>
    </a-modal>

    <!-- 单段交通编辑弹窗 -->
    <a-modal
      v-model:open="segmentModalVisible"
      title="选择交通方式"
      :footer="null"
      @cancel="segmentModalVisible = false"
    >
      <div class="segment-edit-body">
        <p class="segment-edit-tip">为「{{ currentEditingRouteName }}」选择新的交通方式(提交后只会重算这一段):</p>
        <a-space :size="12" wrap>
          <a-button size="large" @click="applySegmentMode('walking')">🚶 步行</a-button>
          <a-button size="large" @click="applySegmentMode('transit')">🚌 公交</a-button>
          <a-button size="large" @click="applySegmentMode('driving')">🚗 自驾</a-button>
          <a-button size="large" @click="applySegmentMode('taxi')">🚕 打车</a-button>
          <a-button size="large" @click="applySegmentMode('riding')">🚲 骑行</a-button>
        </a-space>
      </div>
    </a-modal>

    <!-- 移动景点弹窗 -->
    <a-modal
      v-model:open="moveModal.visible"
      title="移动景点"
      :footer="null"
      :width="520"
      @cancel="moveModal.visible = false"
    >
      <div class="move-modal-body">
        <p class="move-modal-tip">正在移动「{{ moveModal.attrName }}」</p>
        <div class="move-step">
          <div class="move-step-label">1. 选择目标天</div>
          <a-radio-group v-model:value="moveModal.toDayIndex" @change="moveModal.toSlot = undefined">
            <a-radio-button v-for="(d, di) in (tripPlan?.days ?? [])" :key="di" :value="di">
              第{{ d.day_index + 1 }}天
            </a-radio-button>
          </a-radio-group>
        </div>
        <div class="move-step" v-if="moveModal.toDayIndex !== undefined">
          <div class="move-step-label">2. 选择插入位置(两个路线端点之间的空位)</div>
          <div class="move-slot-group">
            <div
              v-for="(slot, si) in moveSlots"
              :key="si"
              class="move-slot-item"
              :class="{ 'move-slot-item-selected': isSlotSelected(slot) }"
              @click="moveModal.toSlot = slot"
            >
              {{ slot.label }}
            </div>
          </div>
        </div>
        <div class="move-modal-actions">
          <a-button @click="moveModal.visible = false">取消</a-button>
          <a-button
            type="primary"
            :disabled="moveModal.toDayIndex === undefined || moveModal.toSlot === undefined"
            @click="confirmMove"
          >
            确认移动
          </a-button>
        </div>
      </div>
    </a-modal>

    <!-- 回到顶部按钮 -->
    <a-back-top :visibility-height="300">
      <div class="back-top-button">
        ↑
      </div>
    </a-back-top>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, nextTick, watch } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { DownOutlined } from '@ant-design/icons-vue'
import AMapLoader from '@amap/amap-jsapi-loader'
import html2canvas from 'html2canvas'
import jsPDF from 'jspdf'
import { replanTripStream, regenerateNarrative } from '@/services/api'
import type { TripPlan, DayPlan, Attraction, Meal, Hotel, ReplanRequest, RouteSegment, SegmentChange, Location } from '@/types'
import { computePlanDiff, attractionDiffKey, mealDiffKey, routeDiffKey } from '@/utils/diff'
import type { PlanDiff, DayDiff, ChangeKind } from '@/utils/diff'

// ============ 时间线数据模型 ============
interface TimelineItem {
  key: string
  type: 'stop' | 'transport'
  kind?: 'hotel' | 'attraction' | 'meal' | 'arrival' | 'departure' | 'unknown'
  name?: string
  attraction?: Attraction
  meal?: Meal
  hotel?: Hotel
  route?: RouteSegment
  routeIndex?: number
  stopIndex?: number
  isStart?: boolean
  isEnd?: boolean
  isCheckout?: boolean
}

const router = useRouter()
const tripPlan = ref<TripPlan | null>(null)
const attractionPhotos = ref<Record<string, string>>({})
const activeSection = ref('overview')
const activeDays = ref<number[]>([0]) // 默认展开第一天

// ============ 一键重排状态 ============
const replanFeedback = ref('')
const replanLoading = ref(false)
const replanProgress = ref(0)
const replanStatus = ref('')
const replanDayIndex = ref<number | undefined>(undefined)
const replanLocation = ref('')
const replanTime = ref('')
const replanBudget = ref<number | undefined>(undefined)
const replanMode = ref<'smart' | 'edit' | 'single_day'>('smart')
const quickFeedbacks = ['下午轻松一点', '下雨了想室内', '减少步行', '多安排美食', '节奏慢一点', '换成室内场馆']

// 编辑模式: 选择「编辑行程」后需点击「开始编辑」才进入可编辑状态
const editing = ref(false)
// 是否真正处于编辑状态(控制景点移动/删除、路段交通切换等交互)
const isEditMode = computed(() => editing.value)
// 是否选择了「编辑行程」模式(用于展示编辑入口按钮)
const isEditModeSelected = computed(() => replanMode.value === 'edit')

// ============ 重排差异标记 ============
const planDiff = ref<PlanDiff | null>(null)
// 编辑行程模式的基线快照(用于标记用户手动调整带来的差异)
const editBaseline = ref<TripPlan | null>(null)

// 切换到非编辑模式时, 若正在编辑则自动取消(丢弃未确认的修改)
watch(replanMode, (mode) => {
  if (mode !== 'edit' && editing.value) {
    cancelEdit()
  }
})

// ============ 单段交通编辑状态 ============
const segmentModalVisible = ref(false)
const editingDayIndex = ref<number>(-1)
const editingRouteIndex = ref<number>(-1)
// 待提交的路段交通方式修改
const pendingSegmentChanges = ref<SegmentChange[]>([])

// ============ 时间线视图状态 ============
const detailModalVisible = ref(false)
const detailItem = ref<TimelineItem | null>(null)
const expandedRouteKeys = ref<Set<string>>(new Set())

const detailModalTitle = computed(() => {
  return detailItem.value ? getStopTitle(detailItem.value) : '详情'
})

const currentEditingRouteName = computed(() => {
  const day = tripPlan.value?.days[editingDayIndex.value]
  const route = day?.routes?.[editingRouteIndex.value]
  return route ? `${route.from_name} → ${route.to_name}` : ''
})

let map: any = null

onMounted(async () => {
  const data = sessionStorage.getItem('tripPlan')
  if (data) {
    tripPlan.value = JSON.parse(data)
    // 加载景点图片
    await loadAttractionPhotos()
    // 等待DOM渲染完成后初始化地图
    await nextTick()
    initMap()
  }
})

const goBack = () => {
  router.push('/')
}

// 润色/重写每日描述与总体建议(用户手动触发)
const narrativeLoading = ref(false)
const onRegenerateNarrative = async () => {
  if (!tripPlan.value) return
  narrativeLoading.value = true
  try {
    const response = await regenerateNarrative(tripPlan.value)
    if (response.success && response.data) {
      tripPlan.value = response.data
      sessionStorage.setItem('tripPlan', JSON.stringify(response.data))
      message.success('描述已更新')
    } else {
      message.error(response.message || '润色失败')
    }
  } catch (error: any) {
    message.error(error.message || '润色失败, 请稍后重试')
  } finally {
    narrativeLoading.value = false
  }
}

// 滚动到指定区域
const scrollToSection = ({ key }: { key: string }) => {
  activeSection.value = key
  const element = document.getElementById(key)
  if (element) {
    element.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
}

// 删除景点(允许某天被清空)
const deleteAttraction = (dayIndex: number, attrIndex: number) => {
  if (!tripPlan.value) return
  const day = tripPlan.value.days[dayIndex]
  const attr = day?.attractions[attrIndex]
  if (!day || !attr) return

  day.attractions.splice(attrIndex, 1)
  removeAttractionNode(day, attr.name)
  message.success('景点已删除')
}

// 移动景点顺序(同天内, ↑/↓)
const moveAttraction = (dayIndex: number, attrIndex: number, direction: 'up' | 'down') => {
  if (!tripPlan.value) return

  const day = tripPlan.value.days[dayIndex]
  const attractions = day.attractions
  let otherIndex = -1
  if (direction === 'up' && attrIndex > 0) otherIndex = attrIndex - 1
  else if (direction === 'down' && attrIndex < attractions.length - 1) otherIndex = attrIndex + 1
  else return

  const nameA = attractions[attrIndex].name
  const nameB = attractions[otherIndex].name
  ;[attractions[attrIndex], attractions[otherIndex]] = [attractions[otherIndex], attractions[attrIndex]]
  swapAttractionNodes(day, nameA, nameB)
}

// ============ 移动景点弹窗 ============
const moveModal = ref<{
  visible: boolean
  fromDayIndex: number
  fromIndex: number
  attrName: string
  toDayIndex?: number
  toSlot?: { nodeIndex: number; attrIndex: number }
}>({
  visible: false,
  fromDayIndex: -1,
  fromIndex: -1,
  attrName: '',
  toDayIndex: undefined,
  toSlot: undefined,
})

const openMoveModal = (dayIndex: number, attrIndex: number) => {
  if (!tripPlan.value) return
  const day = tripPlan.value.days[dayIndex]
  const attr = day?.attractions[attrIndex]
  if (!attr) return

  moveModal.value = {
    visible: true,
    fromDayIndex: dayIndex,
    fromIndex: attrIndex,
    attrName: attr.name,
    toDayIndex: dayIndex,
    toSlot: undefined,
  }
}

// 目标天的可选插入位置: 0 = 最前, 1..N = 某景点之后(末尾为 N)
const moveSlots = computed(() => {
  if (!tripPlan.value || moveModal.value.toDayIndex === undefined) return []
  const day = tripPlan.value.days[moveModal.value.toDayIndex]
  if (!day) return []

  const sameDay = moveModal.value.fromDayIndex === moveModal.value.toDayIndex
  const attrName = moveModal.value.attrName
  const nodes = nodesFromRoutes(day).filter((n) => !(sameDay && n.name === attrName))
  if (nodes.length === 0) {
    return [{ label: '起点酒店之后', nodeIndex: 0, attrIndex: 0 }]
  }

  const attrNames = new Set(day.attractions.map((a) => a.name))
  const slots: { label: string; nodeIndex: number; attrIndex: number }[] = []
  let attrCount = 0
  for (let i = 0; i < nodes.length - 1; i++) {
    if (attrNames.has(nodes[i].name)) attrCount++
    slots.push({
      label: `「${nodes[i].name}」→「${nodes[i + 1].name}」之间`,
      nodeIndex: i + 1,
      attrIndex: attrCount,
    })
  }
  return slots
})

const isSlotSelected = (slot: { nodeIndex: number; attrIndex: number }) => {
  const cur = moveModal.value.toSlot
  return !!cur && cur.nodeIndex === slot.nodeIndex && cur.attrIndex === slot.attrIndex
}

const confirmMove = () => {
  const m = moveModal.value
  if (!tripPlan.value || m.toDayIndex === undefined || m.toSlot === undefined) return

  const fromDay = tripPlan.value.days[m.fromDayIndex]
  const toDay = tripPlan.value.days[m.toDayIndex]
  if (!fromDay || !toDay) {
    moveModal.value.visible = false
    return
  }

  const [attr] = fromDay.attractions.splice(m.fromIndex, 1)
  toDay.attractions.splice(m.toSlot.attrIndex, 0, attr)

  // 仅更新受影响天的路线端点(景点移出/移入)
  if (m.fromDayIndex === m.toDayIndex) {
    removeAttractionNode(toDay, attr.name)
    insertAttractionNode(toDay, attr, m.toSlot.nodeIndex)
  } else {
    removeAttractionNode(fromDay, attr.name)
    insertAttractionNode(toDay, attr, m.toSlot.nodeIndex)
  }

  moveModal.value.visible = false
  moveModal.value.toSlot = undefined
  message.success(`已移动「${attr.name}」`)
}

// ============ 本地路线端点更新(仅随景点移动调整 from/to) ============

interface RouteNode {
  name: string
  address: string
  location?: Location
}

// 从当前路线链构建有序节点(跳过到达/离开缓冲段)
const nodesFromRoutes = (day: DayPlan): RouteNode[] => {
  const routes = (day.routes || []).filter((r) => r.route_type !== 'arrival' && r.route_type !== 'departure')
  const nodes: RouteNode[] = []
  routes.forEach((r, i) => {
    if (i === 0) nodes.push({ name: r.from_name, address: r.from_address || '', location: r.from_location })
    nodes.push({ name: r.to_name, address: r.to_address || '', location: r.to_location })
  })
  return nodes
}

const resolveLocalRouteType = (transportation: string): RouteSegment['route_type'] => {
  const t = (transportation || '').toLowerCase()
  if (t.includes('步行') || t.includes('walk')) return 'walking'
  if (t.includes('自驾') || t.includes('驾车') || t.includes('打车') || t.includes('出租') || t.includes('driving')) return 'driving'
  return 'transit'
}

// 按节点链重建路线: 复用已有 from->to 路线数据, 新相邻对用占位路线
const routesFromNodes = (day: DayPlan, nodes: RouteNode[]): RouteSegment[] => {
  const existing = new Map<string, RouteSegment>()
  ;(day.routes || []).forEach((r) => {
    if (r.route_type === 'arrival' || r.route_type === 'departure') return
    existing.set(routeDiffKey(r.from_name, r.to_name), r)
  })

  const arrivalSeg = (day.routes || []).find((r) => r.route_type === 'arrival')
  const departureSeg = (day.routes || []).find((r) => r.route_type === 'departure')

  const routes: RouteSegment[] = []
  for (let i = 0; i < nodes.length - 1; i++) {
    const from = nodes[i]
    const to = nodes[i + 1]
    const key = routeDiffKey(from.name, to.name)
    const old = existing.get(key)
    if (old) {
      routes.push(old)
    } else {
      routes.push({
        from_name: from.name,
        to_name: to.name,
        from_address: from.address,
        to_address: to.address,
        from_location: from.location,
        to_location: to.location,
        route_type: resolveLocalRouteType(day.transportation),
        distance: 0,
        duration: 0,
        cost: 0,
        description: 'LOCAL_PLACEHOLDER',
        note: '本地调整后待重算',
      })
    }
  }

  if (arrivalSeg) {
    routes.unshift({ ...arrivalSeg, to_name: nodes[0]?.name || arrivalSeg.to_name, to_address: nodes[0]?.address || arrivalSeg.to_address })
  }
  if (departureSeg) {
    const last = nodes[nodes.length - 1]
    routes.push({ ...departureSeg, from_name: last?.name || departureSeg.from_name, from_address: last?.address || departureSeg.from_address })
  }

  return routes
}

// 景点移出: 从节点链删除该景点并重连
const removeAttractionNode = (day: DayPlan, name: string) => {
  const nodes = nodesFromRoutes(day)
  const index = nodes.findIndex((n) => n.name === name)
  if (index >= 0) nodes.splice(index, 1)
  day.routes = routesFromNodes(day, nodes)
}

// 景点移入: 在节点链指定 gap 插入该景点并重连
const insertAttractionNode = (day: DayPlan, attr: Attraction, nodeIndex: number) => {
  const nodes = nodesFromRoutes(day)
  const node: RouteNode = { name: attr.name, address: attr.address || '', location: attr.location }
  const idx = Math.max(0, Math.min(nodeIndex, nodes.length))
  nodes.splice(idx, 0, node)
  day.routes = routesFromNodes(day, nodes)
}

// ↑/↓ 交换相邻景点: 直接交换节点链中的两个景点位置
const swapAttractionNodes = (day: DayPlan, nameA: string, nameB: string) => {
  const nodes = nodesFromRoutes(day)
  const ia = nodes.findIndex((n) => n.name === nameA)
  const ib = nodes.findIndex((n) => n.name === nameB)
  if (ia >= 0 && ib >= 0) {
    ;[nodes[ia], nodes[ib]] = [nodes[ib], nodes[ia]]
  }
  day.routes = routesFromNodes(day, nodes)
}

// 一键重排: 应用快捷反馈
const applyQuickFeedback = (tag: string) => {
  replanFeedback.value = tag
}

// 编辑模式: 开始编辑(捕获基线, 之后可取消)
const startEdit = () => {
  if (!tripPlan.value) return
  editBaseline.value = JSON.parse(JSON.stringify(tripPlan.value)) as TripPlan
  editing.value = true
}

// 编辑模式: 确认编辑(仅本地保存当前修改, 不发请求, 支持多次编辑)
const confirmEdit = () => {
  if (!tripPlan.value) return
  sessionStorage.setItem('tripPlan', JSON.stringify(tripPlan.value))
  editBaseline.value = JSON.parse(JSON.stringify(tripPlan.value)) as TripPlan
  editing.value = false
  message.success('已保存本次编辑')
}

// 编辑模式: 取消编辑(丢弃所有未确认的修改, 恢复到编辑前)
const cancelEdit = async () => {
  if (editBaseline.value && tripPlan.value) {
    tripPlan.value = JSON.parse(JSON.stringify(editBaseline.value)) as TripPlan
    sessionStorage.setItem('tripPlan', JSON.stringify(tripPlan.value))
  }
  pendingSegmentChanges.value = []
  editBaseline.value = null
  editing.value = false
  await refreshMapAndPhotos()
}

// 一键重排: 提交反馈重新规划
const handleReplan = async () => {
  if (!tripPlan.value) return

  const isEdit = isEditModeSelected.value
  const feedback = replanFeedback.value.trim()

  if (!isEdit) {
    if (!feedback) {
      message.warning('请输入你的反馈')
      return
    }
    if (replanMode.value === 'single_day' && replanDayIndex.value === undefined) {
      message.warning('请选择要重排的那一天')
      return
    }
  }

  replanLoading.value = true
  replanProgress.value = 0
  replanStatus.value = '正在初始化...'

  try {
    const beforeJson = JSON.stringify(tripPlan.value)
    // 编辑行程模式: 与进入编辑模式时的基线对比(用户手动调整就是差异来源)
    // 智能/单天模式: 与重排前的当前计划对比
    const diffBase = isEdit && editBaseline.value ? editBaseline.value : tripPlan.value
    const beforePlan = JSON.parse(JSON.stringify(diffBase)) as TripPlan

    const payload: ReplanRequest = {
      trip_plan: tripPlan.value,
      feedback: isEdit ? '编辑行程' : feedback,
      current_day_index: replanDayIndex.value,
      current_location: replanLocation.value.trim() || undefined,
      current_time: replanTime.value.trim() || undefined,
      daily_transport_budget: replanBudget.value,
      mode: replanMode.value,
      segment_changes: isEdit ? getPendingSegmentChanges() : undefined
    }

    const response = await replanTripStream(payload, (progress) => {
      replanProgress.value = progress.percent
      replanStatus.value = progress.status
    })

    replanProgress.value = 100
    replanStatus.value = '✅ 重排完成!'

    if (response.success && response.data) {
      const changed = JSON.stringify(response.data) !== beforeJson
      planDiff.value = computePlanDiff(beforePlan, response.data, { contentOnly: !isEdit })
      tripPlan.value = response.data
      sessionStorage.setItem('tripPlan', JSON.stringify(response.data))

      if (isEdit) {
        pendingSegmentChanges.value = []
        editBaseline.value = null
        editing.value = false
      }

      if (changed) {
        message.success(isEdit ? '行程调整已应用!' : '行程重排成功!')
      } else if (isEdit) {
        message.info('未检测到需要应用的修改')
      } else {
        message.warning('未能生成有效的重排方案, 已保留原计划')
      }

      // 先结束按钮加载态(与进度条保持一致), 避免被后续图片查找/地图刷新阻塞
      replanLoading.value = false
      replanProgress.value = 0
      replanStatus.value = ''

      // 刷新景点图片并重建地图
      await refreshMapAndPhotos()
    } else {
      message.error(response.message || '重排失败')
      replanLoading.value = false
      replanProgress.value = 0
      replanStatus.value = ''
    }
  } catch (error: any) {
    message.error(error.message || '一键重排失败, 请稍后重试')
    replanLoading.value = false
    replanProgress.value = 0
    replanStatus.value = ''
  }
}

const getMealLabel = (type: string): string => {
  const labels: Record<string, string> = {
    breakfast: '早餐',
    lunch: '午餐',
    dinner: '晚餐',
    snack: '小吃'
  }
  return labels[type] || type
}

// 判断某段交通是否可编辑(仅「编辑行程」模式, 且有起终点坐标且不是到达/离开缓冲段)
const isRouteEditable = (route?: RouteSegment): boolean => {
  return isEditMode.value && !!route && !!route.from_location && !!route.to_location && route.route_type !== 'arrival' && route.route_type !== 'departure'
}

// 点击某段交通, 打开编辑弹窗
const editRoute = (dayIndex: number, routeIndex: number) => {
  if (!tripPlan.value) return
  const route = tripPlan.value.days[dayIndex]?.routes?.[routeIndex]
  if (!route || !isRouteEditable(route)) return
  editingDayIndex.value = dayIndex
  editingRouteIndex.value = routeIndex
  segmentModalVisible.value = true
}

// 选择交通方式后记录为待提交修改(点击“重新规划”时统一提交)
const applySegmentMode = (mode: 'walking' | 'transit' | 'taxi' | 'riding' | 'driving') => {
  const dayIndex = editingDayIndex.value
  const routeIndex = editingRouteIndex.value
  if (!tripPlan.value) return
  const route = tripPlan.value.days[dayIndex]?.routes?.[routeIndex]
  if (!route || !route.from_location || !route.to_location) return

  const change: SegmentChange = {
    day_index: dayIndex,
    from_name: route.from_name,
    to_name: route.to_name,
    route_type: mode
  }
  const idx = pendingSegmentChanges.value.findIndex(
    (c) => c.day_index === change.day_index && c.from_name === change.from_name && c.to_name === change.to_name
  )
  if (idx >= 0) {
    pendingSegmentChanges.value[idx] = change
  } else {
    pendingSegmentChanges.value.push(change)
  }
  segmentModalVisible.value = false
  message.success(`已记录该段改为「${getRouteTypeLabel(mode)}」`)
}

// 获取某段待提交的交通方式(仅「编辑行程」模式下展示)
const getPendingMode = (dayIndex: number, fromName: string, toName: string): string => {
  if (!isEditMode.value) return ''
  const found = pendingSegmentChanges.value.find(
    (c) => c.day_index === dayIndex && c.from_name === fromName && c.to_name === toName
  )
  return found?.route_type || ''
}

// 组装待提交的路段修改列表
const getPendingSegmentChanges = (): SegmentChange[] => {
  return [...pendingSegmentChanges.value]
}

const getRouteTypeLabel = (type: string): string => {
  const labels: Record<string, string> = {
    walking: '步行',
    driving: '自驾',
    taxi: '打车',
    transit: '公共交通',
    riding: '骑行',
    arrival: '到达',
    departure: '离开'
  }
  return labels[type] || type
}

const getSlotsLabel = (slots: string[]): string => {
  const zh: Record<string, string> = { morning: '上午', afternoon: '下午', evening: '晚上' }
  return slots.map(s => zh[s] || s).join('/')
}

const getStepIcon = (type: string): string => {
  if (type === 'walking') return '🚶'
  if (type === 'railway') return '🚇'
  return '🚌'
}

const formatDistance = (meters: number): string => {
  if (!meters) return '0米'
  return meters >= 1000 ? `${(meters / 1000).toFixed(1)}公里` : `${Math.round(meters)}米`
}

// ============ 时间线构建与展示辅助 ============

const buildTimeline = (day: DayPlan, prevDay?: DayPlan): TimelineItem[] => {
  const items: TimelineItem[] = []
  const routes = day.routes || []
  const hotelName = day.hotel?.name || ''
  const prevHotelName = prevDay?.hotel?.name || ''
  const prevHotel = prevDay?.hotel
  const attrIndexByName = new Map<string, number>()
  day.attractions.forEach((a, i) => attrIndexByName.set(a.name, i))
  const mealByName = new Map<string, Meal>()
  day.meals.forEach((m) => mealByName.set(m.name, m))

  const classifyStop = (name: string): TimelineItem => {
    if (hotelName && name === hotelName) {
      return { key: `hotel-${name}`, type: 'stop', kind: 'hotel', name, hotel: day.hotel }
    }
    if (prevHotelName && name === prevHotelName) {
      return { key: `checkout-${name}`, type: 'stop', kind: 'hotel', name, hotel: prevHotel, isCheckout: true }
    }
    if (attrIndexByName.has(name)) {
      const idx = attrIndexByName.get(name)!
      return {
        key: `attr-${name}`,
        type: 'stop',
        kind: 'attraction',
        name,
        attraction: day.attractions[idx],
        stopIndex: idx
      }
    }
    if (mealByName.has(name)) {
      return { key: `meal-${name}`, type: 'stop', kind: 'meal', name, meal: mealByName.get(name) }
    }
    if (name === '到达点') return { key: 'arrival', type: 'stop', kind: 'arrival', name: '到达' }
    if (name === '离开点') return { key: 'departure', type: 'stop', kind: 'departure', name: '离开' }
    return { key: `stop-${name}`, type: 'stop', kind: 'unknown', name }
  }

  if (routes.length === 0) {
    // 无路线时的兜底时间线: 酒店 -> 餐饮 -> 景点
    if (day.hotel) items.push(classifyStop(day.hotel.name))
    day.meals.forEach((m) => {
      if (m.location && m.name !== '早餐自理') items.push(classifyStop(m.name))
    })
    day.attractions.forEach((a) => {
      if (a.location) items.push(classifyStop(a.name))
    })
    return items
  }

  let prevTo: string | null = null
  routes.forEach((route, i) => {
    if (i === 0 || route.from_name !== prevTo) {
      items.push(classifyStop(route.from_name))
    }
    items.push({ key: `route-${i}-${route.from_name}-${route.to_name}`, type: 'transport', route, routeIndex: i })
    items.push(classifyStop(route.to_name))
    prevTo = route.to_name
  })

  // 标记酒店起点 / 返回点(退房节点不计入普通酒店)
  const checkoutIndexes = items
    .map((it, i) => (it.type === 'stop' && it.kind === 'hotel' && it.isCheckout ? i : -1))
    .filter((i) => i >= 0)
  const hotelIndexes = items
    .map((it, i) => (it.type === 'stop' && it.kind === 'hotel' && !it.isCheckout ? i : -1))
    .filter((i) => i >= 0)
  if (hotelIndexes.length >= 1) {
    // 起点: 无退房酒店时, 第一个普通酒店是起点(从酒店出发)
    if (checkoutIndexes.length === 0) {
      items[hotelIndexes[0]].isStart = true
    }
    // 终点: 有退房酒店或存在多个普通酒店时, 最后一个普通酒店是返回酒店
    if (hotelIndexes.length >= 2 || checkoutIndexes.length > 0) {
      items[hotelIndexes[hotelIndexes.length - 1]].isEnd = true
    }
  }

  return items
}

const noLocationMeals = (day: DayPlan): Meal[] => {
  return (day.meals || []).filter((m) => !m.location)
}

const getMealIcon = (type?: string): string => {
  const icons: Record<string, string> = { breakfast: '🥐', lunch: '🍜', dinner: '🍱', snack: '🍢' }
  return icons[type || ''] || '🍽️'
}

const getStopIcon = (item: TimelineItem): string => {
  switch (item.kind) {
    case 'hotel':
      return '🏨'
    case 'attraction':
      return '📍'
    case 'meal':
      return getMealIcon(item.meal?.type)
    case 'arrival':
      return '🚩'
    case 'departure':
      return '✈️'
    default:
      return '📍'
  }
}

const getStopTitle = (item: TimelineItem): string => {
  if (item.kind === 'hotel') {
    if (item.isCheckout) return `退房 · ${item.name}`
    if (item.isStart && item.isEnd) return item.name || '酒店'
    if (item.isStart) return `从酒店出发 · ${item.name}`
    if (item.isEnd) return `返回酒店 · ${item.name}`
    return item.name || '酒店'
  }
  if (item.kind === 'meal') {
    return `${getMealLabel(item.meal?.type || '')}：${item.name}`
  }
  return item.name || ''
}

const getStopSubtitle = (item: TimelineItem): string => {
  if (item.kind === 'attraction' && item.attraction) {
    const parts = [item.attraction.category || '景点']
    if (item.attraction.visit_duration) parts.push(`游览约${item.attraction.visit_duration}分钟`)
    if (item.attraction.address) parts.push(item.attraction.address)
    return parts.join(' · ')
  }
  if (item.kind === 'meal' && item.meal) {
    const parts = []
    if (item.meal.address) parts.push(item.meal.address)
    if (item.meal.price_range) parts.push(item.meal.price_range)
    if (item.meal.description) parts.push(item.meal.description)
    return parts.join(' · ')
  }
  if (item.kind === 'hotel' && item.hotel) {
    const parts = []
    if (item.hotel.type) parts.push(item.hotel.type)
    if (item.hotel.price_range) parts.push(item.hotel.price_range)
    if (item.hotel.address) parts.push(item.hotel.address)
    return parts.join(' · ')
  }
  return ''
}

const getTransportIcon = (route?: RouteSegment): string => {
  if (!route) return '➜'
  switch (route.route_type) {
    case 'walking':
      return '🚶'
    case 'transit':
      return '🚇'
    case 'driving':
      return '🚗'
    case 'taxi':
      return '🚕'
    case 'riding':
      return '🚲'
    case 'arrival':
      return '🛬'
    case 'departure':
      return '🛫'
    default:
      return '➜'
  }
}

const getTransportLabel = (route?: RouteSegment): string => {
  if (!route) return ''
  const mode = getRouteTypeLabel(route.route_type)
  const mins = Math.max(1, Math.round((route.duration || 0) / 60))
  if (route.route_type === 'arrival' || route.route_type === 'departure') {
    return `${mode} · 约${mins}分钟${route.note ? ` · ${route.note}` : ''}`
  }
  const parts = [mode, `约${mins}分钟`]
  if (route.distance) parts.push(formatDistance(route.distance))
  if (route.cost) parts.push(`¥${Math.round(route.cost)}`)
  if (route.note) parts.push(route.note)
  return parts.join(' · ')
}

const hasTransportDetails = (route?: RouteSegment): boolean => {
  if (!route) return false
  // 只有打车不需要展示细节
  if (route.route_type === 'taxi') return false
  return !!(
    (route.steps && route.steps.length > 0) ||
    route.transfer_details ||
    route.note ||
    route.from_address ||
    route.to_address ||
    route.description
  )
}

const openStopDetail = (item: TimelineItem) => {
  if (!item.attraction && !item.meal && !item.hotel) return
  detailItem.value = item
  detailModalVisible.value = true
}

const toggleRouteSteps = (key: string) => {
  const next = new Set(expandedRouteKeys.value)
  if (next.has(key)) {
    next.delete(key)
  } else {
    next.add(key)
  }
  expandedRouteKeys.value = next
}

const isRouteExpanded = (key: string): boolean => {
  return expandedRouteKeys.value.has(key)
}

const onTransportClick = (day: DayPlan, item: TimelineItem) => {
  if (!item.route) return
  if (isEditMode.value && isRouteEditable(item.route)) {
    editRoute(day.day_index, item.routeIndex ?? 0)
    return
  }
  if (hasTransportDetails(item.route)) {
    toggleRouteSteps(item.key)
  }
}

// ============ 重排差异查询辅助 ============

const getDayDiff = (dayIndex: number): DayDiff | undefined => {
  return planDiff.value?.days[dayIndex]
}

const getAttractionChange = (dayIndex: number, name: string): ChangeKind | undefined => {
  return planDiff.value?.days[dayIndex]?.attractions[attractionDiffKey(name)]
}

const getMealChange = (dayIndex: number, meal?: Meal): ChangeKind | undefined => {
  if (!meal) return undefined
  return planDiff.value?.days[dayIndex]?.meals[mealDiffKey(meal.type, meal.name)]
}

const getRouteChange = (dayIndex: number, route?: RouteSegment): ChangeKind | undefined => {
  if (!route) return undefined
  return planDiff.value?.days[dayIndex]?.routes[routeDiffKey(route.from_name, route.to_name)]
}

const changeKindLabel = (kind?: ChangeKind): string => {
  switch (kind) {
    case 'added':
      return '新增'
    case 'removed':
      return '移除'
    case 'changed':
      return '调整'
    case 'moved':
      return '移动'
    default:
      return ''
  }
}

const changeKindColor = (kind?: ChangeKind): string => {
  switch (kind) {
    case 'added':
      return 'green'
    case 'removed':
      return 'red'
    case 'changed':
      return 'orange'
    case 'moved':
      return 'purple'
    default:
      return 'default'
  }
}

// 路线变更标签文案
const routeChangeText = (kind?: ChangeKind): string => {
  switch (kind) {
    case 'added':
      return '新增路线'
    case 'changed':
      return '路线已改'
    case 'removed':
      return '路线移除'
    default:
      return '路线变更'
  }
}

// 时间线停靠点的差异高亮 class
const stopDiffClass = (dayIndex: number, item: TimelineItem): string => {
  let kind: ChangeKind | undefined
  if (item.kind === 'attraction') {
    kind = getAttractionChange(dayIndex, item.name || '')
  } else if (item.kind === 'meal') {
    kind = getMealChange(dayIndex, item.meal)
  } else if (item.kind === 'hotel') {
    kind = getDayDiff(dayIndex)?.hotelChanged ? 'changed' : undefined
  }
  if (!kind) return ''
  return `diff-stop-${kind}`
}

// 该天被移除的景点/餐饮名称(用于提示)
const getRemovedItems = (dayIndex: number): string[] => {
  const dayDiff = planDiff.value?.days[dayIndex]
  if (!dayDiff) return []
  const names: string[] = []
  Object.entries(dayDiff.attractions).forEach(([name, kind]) => {
    if (kind === 'removed') names.push(name)
  })
  Object.entries(dayDiff.meals).forEach(([key, kind]) => {
    if (kind === 'removed') names.push(key.slice(key.indexOf(':') + 1))
  })
  return names
}

const clearDiff = () => {
  planDiff.value = null
}

// 加载所有景点图片
const loadAttractionPhotos = async () => {
  if (!tripPlan.value) return

  const promises: Promise<void>[] = []

  tripPlan.value.days.forEach(day => {
    day.attractions.forEach(attraction => {
      const apiBase = import.meta.env.VITE_API_BASE_URL ?? ''
      const promise = fetch(`${apiBase}/api/poi/photo?name=${encodeURIComponent(attraction.name)}`)
        .then(res => res.json())
        .then(data => {
          if (data.success && data.data.photo_url) {
            attractionPhotos.value[attraction.name] = data.data.photo_url
          }
        })
        .catch(err => {
          console.error(`获取${attraction.name}图片失败:`, err)
        })

      promises.push(promise)
    })
  })

  await Promise.all(promises)
}

// 获取景点图片
const getAttractionImage = (name: string, index: number): string => {
  // 如果已加载真实图片,返回真实图片
  if (attractionPhotos.value[name]) {
    return attractionPhotos.value[name]
  }

  // 返回一个纯色占位图(避免跨域问题)
  const colors = [
    { start: '#667eea', end: '#764ba2' },
    { start: '#f093fb', end: '#f5576c' },
    { start: '#4facfe', end: '#00f2fe' },
    { start: '#43e97b', end: '#38f9d7' },
    { start: '#fa709a', end: '#fee140' }
  ]
  const colorIndex = index % colors.length
  const { start, end } = colors[colorIndex]

  // 使用base64编码避免中文问题
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300">
    <defs>
      <linearGradient id="grad${index}" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" style="stop-color:${start};stop-opacity:1" />
        <stop offset="100%" style="stop-color:${end};stop-opacity:1" />
      </linearGradient>
    </defs>
    <rect width="400" height="300" fill="url(#grad${index})"/>
    <text x="50%" y="50%" dominant-baseline="middle" text-anchor="middle" font-family="sans-serif" font-size="24" font-weight="bold" fill="white">${name}</text>
  </svg>`

  return `data:image/svg+xml;base64,${btoa(unescape(encodeURIComponent(svg)))}`
}

// 图片加载失败时的处理
const handleImageError = (event: Event) => {
  const img = event.target as HTMLImageElement
  // 使用灰色占位图
  img.src = 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="400" height="300"%3E%3Crect width="400" height="300" fill="%23f0f0f0"/%3E%3Ctext x="50%25" y="50%25" dominant-baseline="middle" text-anchor="middle" font-family="sans-serif" font-size="18" fill="%23999"%3E图片加载失败%3C/text%3E%3C/svg%3E'
}



// ============ 导出辅助函数 ============

// 景点标记(含名称和坐标)
interface AttractionMarker {
  name: string
  longitude: number
  latitude: number
  dayIndex: number
}

// 静态地图图片及标题
interface StaticMapImage {
  src: string
  title: string
}

// 收集所有景点(含名称和坐标, 用于静态地图)
const collectAttractions = (): AttractionMarker[] => {
  const list: AttractionMarker[] = []
  if (!tripPlan.value) return list

  tripPlan.value.days.forEach((day, dayIndex) => {
    day.attractions.forEach(attr => {
      if (attr.location?.longitude && attr.location?.latitude) {
        list.push({
          name: attr.name,
          longitude: attr.location.longitude,
          latitude: attr.location.latitude,
          dayIndex
        })
      }
    })
  })

  return list
}

// 分组景点: 总数≤10时一张总图; 否则按天分组(单天超过10再切分)
// 高德静态地图API限制单张最多10个标注点/标签
const groupAttractionsForMap = (attractions: AttractionMarker[]): { title: string; items: AttractionMarker[] }[] => {
  if (attractions.length === 0) return []

  if (attractions.length <= 10) {
    return [{ title: '全部景点', items: attractions }]
  }

  const groups: { title: string; items: AttractionMarker[] }[] = []
  const byDay = new Map<number, AttractionMarker[]>()
  attractions.forEach(a => {
    if (!byDay.has(a.dayIndex)) byDay.set(a.dayIndex, [])
    byDay.get(a.dayIndex)!.push(a)
  })

  byDay.forEach((items, dayIndex) => {
    for (let i = 0; i < items.length; i += 10) {
      const chunk = items.slice(i, i + 10)
      const title = items.length > 10 ? `第${dayIndex + 1}天(${Math.floor(i / 10) + 1})` : `第${dayIndex + 1}天`
      groups.push({ title, items: chunk })
    }
  })

  return groups
}

// 请求单张静态地图并转为dataURL(带景点名称标签)
const fetchStaticMapImage = async (items: AttractionMarker[]): Promise<string> => {
  const base = import.meta.env.VITE_API_BASE_URL ?? ''
  const markers = encodeURIComponent(items.map(a => `${a.longitude},${a.latitude}`).join(';'))
  const names = encodeURIComponent(items.map(a => a.name).join(';'))

  const resp = await fetch(`${base}/api/map/static-image?markers=${markers}&names=${names}&size=750*500`)
  if (!resp.ok) {
    throw new Error(`静态地图请求失败: ${resp.status}`)
  }

  const blob = await resp.blob()
  const dataURL = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as string)
    reader.onerror = () => reject(new Error('读取地图图片失败'))
    reader.readAsDataURL(blob)
  })

  // 预解码, 确保html2canvas能正确渲染
  await new Promise<void>((resolve) => {
    const img = new Image()
    img.onload = () => resolve()
    img.onerror = () => resolve()
    img.src = dataURL
  })

  return dataURL
}

// 获取所有静态地图图片(所有景点标记都包含, 带名称标签)
const getStaticMapImages = async (): Promise<StaticMapImage[]> => {
  const attractions = collectAttractions()
  const groups = groupAttractionsForMap(attractions)

  const results: StaticMapImage[] = []
  for (const group of groups) {
    try {
      const src = await fetchStaticMapImage(group.items)
      results.push({ src, title: group.title })
    } catch (err) {
      console.error(`获取静态地图失败(${group.title}):`, err)
    }
  }

  return results
}

// 将导出容器中的动态地图替换为静态地图图片
const replaceMapWithStaticImage = async (container: HTMLElement) => {
  const mapDiv = container.querySelector('#amap-container') as HTMLElement | null
  if (!mapDiv) return

  const images = await getStaticMapImages()

  // 设置地图卡片主体高度(克隆后部分scoped样式可能失效)
  const cardBody = mapDiv.closest('.ant-card-body') as HTMLElement | null
  if (cardBody) {
    cardBody.style.setProperty('height', 'auto')
    cardBody.style.setProperty('min-height', '500px')
    cardBody.style.setProperty('padding', '0')
    cardBody.style.setProperty('overflow', 'hidden')
  }

  mapDiv.style.setProperty('width', '100%')
  mapDiv.style.setProperty('height', 'auto')
  mapDiv.style.setProperty('background', '#e8eef5')

  if (images.length > 0) {
    const showTitle = images.length > 1
    mapDiv.innerHTML = images.map((img) => `
      <div style="margin-bottom:12px;">
        <img src="${img.src}" alt="${img.title}" style="width:100%;height:auto;display:block;border-radius:8px;" />
        ${showTitle ? `<div style="text-align:center;padding:8px 12px;font-size:14px;font-weight:600;color:#333;background:#ffffff;">${img.title}</div>` : ''}
      </div>
    `).join('')
  } else {
    mapDiv.innerHTML = '<div style="width:100%;height:500px;display:flex;align-items:center;justify-content:center;color:#999;font-size:14px;">地图暂不可用</div>'
  }
}

// 应用导出容器的统一样式
const applyExportStyles = (container: HTMLElement) => {
  // 先捕获需要特殊样式的元素(后面会移除class, 提前保存引用)
  const hotelCards = Array.from(container.querySelectorAll('.hotel-card')) as HTMLElement[]
  const weatherCards = Array.from(container.querySelectorAll('.weather-card')) as HTMLElement[]
  const budgetTotal = container.querySelector('.budget-total') as HTMLElement | null
  const budgetItems = Array.from(container.querySelectorAll('.budget-item')) as HTMLElement[]

  // 移除所有ant-card类, 替换为纯div
  const cards = container.querySelectorAll('.ant-card')
  cards.forEach((card) => {
    const cardEl = card as HTMLElement
    cardEl.className = '' // 移除所有类
    cardEl.style.setProperty('background-color', '#ffffff')
    cardEl.style.setProperty('border-radius', '12px')
    cardEl.style.setProperty('box-shadow', '0 4px 12px rgba(0, 0, 0, 0.1)')
    cardEl.style.setProperty('margin-bottom', '20px')
    cardEl.style.setProperty('overflow', 'hidden')
  })

  // 处理卡片头部
  container.querySelectorAll('.ant-card-head').forEach((head) => {
    const headEl = head as HTMLElement
    headEl.style.setProperty('background-color', '#667eea')
    headEl.style.setProperty('color', '#ffffff')
    headEl.style.setProperty('padding', '16px 24px')
    headEl.style.setProperty('font-size', '18px')
    headEl.style.setProperty('font-weight', '600')
  })

  // 处理卡片内容
  container.querySelectorAll('.ant-card-body').forEach((body) => {
    const bodyEl = body as HTMLElement
    bodyEl.style.setProperty('background-color', '#ffffff')
    bodyEl.style.setProperty('padding', '24px')
  })

  // 使所有折叠面板内容在导出中可见(force-render已确保内容在DOM中)
  container.querySelectorAll('.ant-collapse-content').forEach((el) => {
    const contentEl = el as HTMLElement
    contentEl.style.setProperty('display', 'block')
    contentEl.style.setProperty('height', 'auto')
    contentEl.style.setProperty('overflow', 'visible')
  })

  // 特殊样式在通用样式之后应用, 保证优先级
  hotelCards.forEach((card) => {
    const head = card.querySelector('.ant-card-head') as HTMLElement
    if (head) {
      head.style.setProperty('background-color', '#1976d2')
    }
    card.style.setProperty('background-color', '#e3f2fd')
  })

  weatherCards.forEach((card) => {
    card.style.setProperty('background-color', '#e0f7fa')
  })

  if (budgetTotal) {
    budgetTotal.style.setProperty('background-color', '#667eea')
    budgetTotal.style.setProperty('color', '#ffffff')
    budgetTotal.style.setProperty('padding', '20px')
    budgetTotal.style.setProperty('border-radius', '12px')
    budgetTotal.style.setProperty('margin-bottom', '20px')
  }

  budgetItems.forEach((item) => {
    item.style.setProperty('background-color', '#f5f7fa')
    item.style.setProperty('padding', '16px')
    item.style.setProperty('border-radius', '8px')
    item.style.setProperty('margin-bottom', '12px')
  })
}

// 准备导出容器: 克隆内容 + 统一样式 + 替换地图
const prepareExportContainer = async (): Promise<HTMLElement> => {
  const element = document.querySelector('.main-content') as HTMLElement
  if (!element) {
    throw new Error('未找到内容元素')
  }

  // 1. 创建导出容器并克隆内容(force-render已保证所有天内容都在DOM中)
  const exportContainer = document.createElement('div')
  exportContainer.style.width = element.offsetWidth + 'px'
  exportContainer.style.backgroundColor = '#f5f7fa'
  exportContainer.style.padding = '20px'
  exportContainer.innerHTML = element.innerHTML

  // 2. 统一导出样式(同时让折叠面板内容全部可见)
  applyExportStyles(exportContainer)

  // 2.5 导出时移除"一键重排"交互区
  const replanCard = exportContainer.querySelector('#replan')
  if (replanCard && replanCard.parentNode) {
    replanCard.parentNode.removeChild(replanCard)
  }

  // 3. 替换动态地图为静态地图图片(修复导出地图空白问题)
  await replaceMapWithStaticImage(exportContainer)

  // 4. 添加到body(隐藏)
  exportContainer.style.position = 'absolute'
  exportContainer.style.left = '-9999px'
  exportContainer.style.top = '0'
  document.body.appendChild(exportContainer)

  return exportContainer
}

// 导出为图片
const exportAsImage = async () => {
  let exportContainer: HTMLElement | null = null
  try {
    message.loading({ content: '正在生成图片...', key: 'export', duration: 0 })

    exportContainer = await prepareExportContainer()

    const canvas = await html2canvas(exportContainer, {
      backgroundColor: '#f5f7fa',
      scale: 2,
      logging: false,
      useCORS: true,
      allowTaint: true
    })

    const link = document.createElement('a')
    link.download = `旅行计划_${tripPlan.value?.city}_${new Date().getTime()}.png`
    link.href = canvas.toDataURL('image/png')
    link.click()

    message.success({ content: '图片导出成功!', key: 'export' })
  } catch (error: any) {
    console.error('导出图片失败:', error)
    message.error({ content: `导出图片失败: ${error.message}`, key: 'export' })
  } finally {
    if (exportContainer && exportContainer.parentNode) {
      exportContainer.parentNode.removeChild(exportContainer)
    }
  }
}

// 导出为PDF
const exportAsPDF = async () => {
  let exportContainer: HTMLElement | null = null
  try {
    message.loading({ content: '正在生成PDF...', key: 'export', duration: 0 })

    exportContainer = await prepareExportContainer()

    const canvas = await html2canvas(exportContainer, {
      backgroundColor: '#f5f7fa',
      scale: 2,
      logging: false,
      useCORS: true,
      allowTaint: true
    })

    const imgData = canvas.toDataURL('image/png')
    const pdf = new jsPDF({
      orientation: 'portrait',
      unit: 'mm',
      format: 'a4'
    })

    const imgWidth = 210 // A4宽度(mm)
    const imgHeight = (canvas.height * imgWidth) / canvas.width

    // 如果内容高度超过一页, 分页处理
    let heightLeft = imgHeight
    let position = 0

    pdf.addImage(imgData, 'PNG', 0, position, imgWidth, imgHeight)
    heightLeft -= 297 // A4高度

    while (heightLeft > 0) {
      position = heightLeft - imgHeight
      pdf.addPage()
      pdf.addImage(imgData, 'PNG', 0, position, imgWidth, imgHeight)
      heightLeft -= 297
    }

    pdf.save(`旅行计划_${tripPlan.value?.city}_${new Date().getTime()}.pdf`)

    message.success({ content: 'PDF导出成功!', key: 'export' })
  } catch (error: any) {
    console.error('导出PDF失败:', error)
    message.error({ content: `导出PDF失败: ${error.message}`, key: 'export' })
  } finally {
    if (exportContainer && exportContainer.parentNode) {
      exportContainer.parentNode.removeChild(exportContainer)
    }
  }
}

// 初始化地图
const initMap = async () => {
  try {
    const amapKey = import.meta.env.VITE_AMAP_WEB_JS_KEY
    if (!amapKey) {
      message.error('未配置高德 JS API Key: 请在 frontend/.env.local 填写 VITE_AMAP_WEB_JS_KEY')
      return
    }
    if (!import.meta.env.VITE_AMAP_SECURITY_CODE) {
      message.warning('未配置高德安全密钥(VITE_AMAP_SECURITY_CODE), 地图接口可能被拒')
    }

    const AMap = await AMapLoader.load({
      key: amapKey, // 高德地图Web端(JS API) Key —— 服务平台必须是「Web端(JS API)」, 不能复用后端 Web服务 Key
      version: '2.0',
      plugins: ['AMap.Marker', 'AMap.Polyline', 'AMap.InfoWindow']
    })

    // 创建地图实例
    map = new AMap.Map('amap-container', {
      zoom: 12,
      center: [116.397128, 39.916527], // 默认中心点(北京)
      viewMode: '3D'
    })

    // 添加景点标记
    addAttractionMarkers(AMap)

    message.success('地图加载成功')
  } catch (error) {
    console.error('地图加载失败:', error)
    message.error('地图加载失败')
  }
}

// 刷新景点图片并重建地图(计划变更后调用)
const refreshMapAndPhotos = async () => {
  attractionPhotos.value = {}
  await loadAttractionPhotos()
  if (map) {
    map.destroy()
  }
  await nextTick()
  initMap()
}

// 添加景点/餐厅标记
const addAttractionMarkers = (AMap: any) => {
  if (!tripPlan.value) return

  const markers: any[] = []
  const allPoints: any[] = []

  // 收集所有有坐标的景点
  tripPlan.value.days.forEach((day, dayIndex) => {
    day.attractions.forEach((attraction, attrIndex) => {
      if (attraction.location?.longitude && attraction.location?.latitude) {
        allPoints.push({
          ...attraction,
          dayIndex,
          kind: 'attraction',
          indexLabel: `${dayIndex + 1}-${attrIndex + 1}`
        })
      }
    })

    // 收集所有有坐标的餐厅(美食Agent推荐的带经纬度餐厅)
    day.meals.forEach((meal, mealIndex) => {
      if (meal.location?.longitude && meal.location?.latitude) {
        allPoints.push({
          ...meal,
          dayIndex,
          kind: 'meal',
          indexLabel: `${dayIndex + 1}-${mealIndex + 1}`
        })
      }
    })
  })

  // 创建标记
  allPoints.forEach((point, index) => {
    const isMeal = point.kind === 'meal'
    const color = isMeal ? '#fa8c16' : '#4CAF50'
    const marker = new AMap.Marker({
      position: [point.location.longitude, point.location.latitude],
      title: point.name,
      label: {
        content: `<div style="background: ${color}; color: white; padding: 4px 8px; border-radius: 4px; font-size: 12px;">${isMeal ? '🍴' : index + 1}</div>`,
        offset: new AMap.Pixel(0, -30)
      }
    })

    // 创建信息窗口
    const infoWindow = new AMap.InfoWindow({
      content: `
        <div style="padding: 10px;">
          <h4 style="margin: 0 0 8px 0;">${isMeal ? '🍴 ' : ''}${point.name}</h4>
          <p style="margin: 4px 0;"><strong>地址:</strong> ${point.address || '-'}</p>
          <p style="margin: 4px 0; color: #1890ff;"><strong>第${point.dayIndex + 1}天 ${isMeal ? '餐厅' : '景点'}</strong></p>
        </div>
      `,
      offset: new AMap.Pixel(0, -30)
    })

    // 点击标记显示信息窗口
    marker.on('click', () => {
      infoWindow.open(map, marker.getPosition())
    })

    markers.push(marker)
  })

  // 添加标记到地图
  map.add(markers)

  // 自动调整视野以包含所有标记
  if (allPoints.length > 0) {
    map.setFitView(markers)
  }

  // 注: 动态地图不绘制真实路线(避免地图过于杂乱), 路线详情展示在行程文字里
}
</script>

<style scoped>
.result-container {
  min-height: 100vh;
  background: linear-gradient(135deg, #f5f7fa 0%, #c3cfe2 100%);
  padding: 40px 20px;
}

.page-header {
  max-width: 1200px;
  margin: 0 auto 30px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  animation: fadeInDown 0.6s ease-out;
}

.back-button {
  border-radius: 8px;
  font-weight: 500;
}

/* 内容布局 */
.content-wrapper {
  max-width: 1400px;
  margin: 0 auto;
  display: flex;
  gap: 24px;
}

.side-nav {
  width: 240px;
  flex-shrink: 0;
}

.side-nav :deep(.ant-menu) {
  border-radius: 12px;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.08);
  background: white;
}

.side-nav :deep(.ant-menu-item) {
  margin: 4px 8px;
  border-radius: 8px;
  transition: all 0.3s ease;
}

.side-nav :deep(.ant-menu-item-selected) {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
}

.side-nav :deep(.ant-menu-item:hover) {
  background: rgba(102, 126, 234, 0.1);
}

.main-content {
  flex: 1;
  min-width: 0;
}

/* 景点图片样式 */
.attraction-image-wrapper {
  position: relative;
  margin-bottom: 12px;
  border-radius: 8px;
  overflow: hidden;
}

.attraction-image {
  width: 100%;
  height: 200px;
  object-fit: cover;
  transition: transform 0.3s ease;
}

.attraction-image-wrapper:hover .attraction-image {
  transform: scale(1.05);
}

.attraction-badge {
  position: absolute;
  top: 12px;
  left: 12px;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: bold;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
}

.badge-number {
  font-size: 18px;
}

.price-tag {
  position: absolute;
  top: 12px;
  right: 12px;
  background: rgba(255, 77, 79, 0.9);
  color: white;
  padding: 4px 12px;
  border-radius: 12px;
  font-weight: bold;
  font-size: 14px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
}

/* 天气卡片样式 */
.weather-card {
  background: linear-gradient(135deg, #e0f7fa 0%, #b2ebf2 100%);
  border: none !important;
  transition: all 0.3s ease;
}

.weather-card:hover {
  transform: translateY(-4px);
  box-shadow: 0 8px 16px rgba(0, 0, 0, 0.15);
}

.weather-date {
  font-size: 16px;
  font-weight: bold;
  color: #00796b;
  margin-bottom: 12px;
  text-align: center;
}

.weather-info-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
}

.weather-icon {
  font-size: 24px;
}

.weather-label {
  font-size: 12px;
  color: #666;
}

.weather-value {
  font-size: 16px;
  font-weight: 600;
  color: #00796b;
}

.weather-wind {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid rgba(0, 121, 107, 0.2);
  text-align: center;
  color: #00796b;
  font-size: 14px;
}

/* 回到顶部按钮 */
.back-top-button {
  width: 50px;
  height: 50px;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
  font-weight: bold;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
  cursor: pointer;
  transition: all 0.3s ease;
}

.back-top-button:hover {
  transform: scale(1.1);
  box-shadow: 0 6px 16px rgba(0, 0, 0, 0.4);
}

/* 餐饮与路线样式 */
.meal-info {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.meal-name {
  font-weight: 600;
  color: #333;
}

.meal-address {
  color: #666;
  font-size: 13px;
}

.meal-desc {
  color: #888;
  font-size: 13px;
}

.route-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.route-item {
  padding: 12px 16px;
  background: linear-gradient(135deg, #f5f7fa 0%, #ffffff 100%);
  border: 1px solid #e8e8e8;
  border-radius: 8px;
}

.route-item-editable {
  cursor: pointer;
  border-color: #91caff;
  transition: all 0.2s ease;
}

.route-item-editable:hover {
  border-color: #1890ff;
  box-shadow: 0 4px 12px rgba(24, 144, 255, 0.15);
  transform: translateY(-1px);
}

.route-edit-hint {
  margin-left: auto;
  color: #1890ff;
  font-size: 14px;
  opacity: 0.7;
}

.route-item-editable:hover .route-edit-hint {
  opacity: 1;
}

.segment-edit-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.segment-edit-tip {
  color: #666;
  font-size: 14px;
  margin: 0;
}

.segment-edit-hint-panel {
  padding: 12px 16px;
  background: linear-gradient(135deg, #e6f7ff 0%, #f0f5ff 100%);
  border: 1px solid #91caff;
  border-radius: 8px;
  color: #0958d9;
  font-size: 14px;
  line-height: 1.7;
}

.route-pending-tag {
  color: #722ed1;
  font-weight: 600;
}

/* 移动景点弹窗 */
.move-modal-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.move-modal-tip {
  color: #333;
  font-size: 14px;
  margin: 0;
}

.move-step {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.move-step-label {
  font-size: 13px;
  font-weight: 600;
  color: #666;
}

.move-slot-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 260px;
  overflow-y: auto;
}

.move-slot-item {
  padding: 8px 12px;
  border: 1px solid #e8e8e8;
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.2s ease;
  font-size: 13px;
  color: #333;
  white-space: normal;
  line-height: 1.5;
}

.move-slot-item:hover {
  border-color: #91caff;
  background: #f0f5ff;
}

.move-slot-item-selected {
  border-color: #667eea;
  background: #e6e9ff;
  color: #4527a0;
  font-weight: 600;
  box-shadow: 0 0 0 2px rgba(102, 126, 234, 0.2);
}

.move-modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  margin-top: 4px;
}

.route-line {
  font-weight: 600;
  color: #333;
  display: flex;
  align-items: center;
  gap: 8px;
}

.route-arrow {
  color: #1890ff;
  font-weight: 700;
}

.route-meta {
  margin-top: 6px;
  color: #1890ff;
  font-size: 13px;
  font-weight: 500;
}

.route-cost {
  color: #fa541c;
}

.route-note {
  color: #fa8c16;
  font-weight: 600;
}

.route-details {
  margin-top: 6px;
  color: #666;
  font-size: 13px;
}

.route-steps {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.route-step {
  display: flex;
  gap: 10px;
  padding: 8px 12px;
  background: #f0f7ff;
  border-left: 3px solid #1890ff;
  border-radius: 6px;
}

.step-icon {
  font-size: 18px;
  line-height: 1.4;
}

.step-body {
  flex: 1;
  min-width: 0;
}

.step-title {
  font-weight: 600;
  color: #333;
}

.step-stops {
  color: #1890ff;
  font-weight: 500;
}

.step-via {
  margin-left: 6px;
  color: #fa8c16;
  font-size: 12px;
}

.step-meta {
  margin-top: 2px;
  color: #888;
  font-size: 12px;
}

/* 酒店卡片样式 */
.hotel-card {
  background: linear-gradient(135deg, #e3f2fd 0%, #bbdefb 100%);
  border: none !important;
}

.hotel-card :deep(.ant-card-head) {
  background: linear-gradient(135deg, #1976d2 0%, #1565c0 100%);
}

.hotel-title {
  color: white !important;
  font-weight: 600;
}

/* ============ 行程时间线样式 ============ */
.timeline {
  display: flex;
  flex-direction: column;
  padding: 4px 0;
}

.timeline-notes {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 12px;
  margin-bottom: 12px;
  background: #f6f8fb;
  border: 1px dashed #d9d9d9;
  border-radius: 8px;
}

.timeline-note-label {
  font-size: 13px;
  color: #888;
  font-weight: 600;
}

.timeline-note-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 10px;
  background: #fff;
  border: 1px solid #e8e8e8;
  border-radius: 12px;
  font-size: 12px;
  color: #666;
}

/* 交通段 */
.timeline-transport {
  display: flex;
  align-items: stretch;
}

.timeline-transport.transport-editable {
  cursor: pointer;
}

.timeline-transport.transport-expandable {
  cursor: pointer;
}

.transport-rail {
  width: 2px;
  flex-shrink: 0;
  margin: 0 0 0 32px;
  background: #d9d9d9;
}

.transport-rail.dashed {
  background: repeating-linear-gradient(to bottom, #d9d9d9 0 6px, transparent 6px 12px);
}

.transport-body {
  flex: 1;
  min-width: 0;
  padding: 4px 0 4px 4px;
}

.transport-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 13px;
  line-height: 1.6;
}

.transport-icon {
  font-size: 15px;
}

.transport-label {
  font-weight: 600;
  color: #1890ff;
}

.transport-edit-hint {
  font-size: 12px;
  color: #722ed1;
  font-weight: 600;
}

.transport-toggle {
  font-size: 12px;
  color: #666;
  cursor: pointer;
  padding: 0 4px;
  border-radius: 4px;
}

.transport-toggle:hover {
  color: #1890ff;
  background: #f0f5ff;
}

.timeline-transport.transport-editable:hover .transport-label {
  color: #722ed1;
}

/* 交通细节展开面板 */
.transport-details {
  margin-top: 8px;
  padding: 10px 12px;
  background: #f0f7ff;
  border-left: 3px solid #1890ff;
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.transport-route-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.transport-stop-name {
  font-weight: 600;
  color: #333;
  font-size: 13px;
}

.transport-route-arrow {
  color: #1890ff;
  font-weight: 700;
}

.transport-address {
  color: #666;
  font-size: 12px;
}

/* 停靠点 */
.timeline-stop {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  cursor: pointer;
  transition: all 0.2s ease;
  border: 1px solid transparent;
}

.timeline-stop:hover {
  background: #f5f8ff;
  border-color: #d6e4ff;
}

.stop-marker {
  width: 40px;
  height: 40px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  border-radius: 50%;
  background: #f0f5ff;
  border: 2px solid #d6e4ff;
}

.stop-hotel .stop-marker {
  background: #e3f2fd;
  border-color: #90caf9;
}

.stop-attraction .stop-marker {
  background: #e8f5e9;
  border-color: #a5d6a7;
}

.stop-meal .stop-marker {
  background: #fff3e0;
  border-color: #ffcc80;
}

.stop-arrival .stop-marker,
.stop-departure .stop-marker {
  background: #f3e5f5;
  border-color: #ce93d8;
}

.stop-emoji {
  line-height: 1;
}

.stop-content {
  flex: 1;
  min-width: 0;
}

.stop-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.stop-name {
  font-weight: 600;
  color: #333;
  font-size: 15px;
}

.stop-tag {
  margin: 0;
}

.stop-subtitle {
  margin-top: 2px;
  font-size: 12px;
  color: #999;
  line-height: 1.5;
}

.stop-chevron {
  color: #bbb;
  font-size: 20px;
  align-self: center;
  flex-shrink: 0;
  transition: transform 0.2s ease, color 0.2s ease;
}

.timeline-stop:hover .stop-chevron {
  color: #667eea;
  transform: translateX(2px);
}

.stop-edit-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

/* 时间线详情弹窗 */
.detail-image {
  margin-bottom: 16px;
  border-radius: 10px;
  overflow: hidden;
}

.detail-image img {
  width: 100%;
  height: 220px;
  object-fit: cover;
  display: block;
}

.detail-descriptions {
  margin-top: 4px;
}

/* 顶部信息区布局 */
.top-info-section {
  display: flex;
  gap: 20px;
  margin-bottom: 20px;
}

.left-info {
  flex: 0 0 400px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.right-map {
  flex: 1;
}

/* 行程概览卡片 */
.overview-card {
  height: fit-content;
}

.overview-content {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.degradation-alert {
  margin-bottom: 12px;
}

.degradation-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.7;
}

.info-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.info-label {
  font-size: 14px;
  font-weight: 600;
  color: #666;
}

.info-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.info-value {
  font-size: 15px;
  color: #333;
  line-height: 1.6;
}

/* 预算卡片 */
.budget-card {
  height: fit-content;
}

.budget-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 16px;
  margin-bottom: 16px;
}

.budget-item {
  text-align: center;
  padding: 12px;
  background: linear-gradient(135deg, #f5f7fa 0%, #ffffff 100%);
  border-radius: 8px;
  border: 1px solid #e8e8e8;
}

.budget-label {
  font-size: 13px;
  color: #666;
  margin-bottom: 8px;
}

.budget-value {
  font-size: 20px;
  font-weight: 700;
  color: #1890ff;
}

.budget-total {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 16px;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  border-radius: 8px;
  color: white;
}

.total-label {
  font-size: 16px;
  font-weight: 600;
}

.total-value {
  font-size: 28px;
  font-weight: 700;
}

/* 地图卡片 */
.map-card {
  height: 100%;
  min-height: 500px;
}

.map-card :deep(.ant-card-body) {
  height: calc(100% - 57px);
  padding: 0;
}

/* 一键重排卡片 */
.replan-card {
  margin-top: 20px;
  background: linear-gradient(135deg, #ffffff 0%, #f7f5ff 100%);
}

.replan-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.replan-intro {
  color: #666;
  font-size: 14px;
  line-height: 1.7;
  padding: 12px 16px;
  background: linear-gradient(135deg, #f5f7fa 0%, #ffffff 100%);
  border: 1px solid #e8e8e8;
  border-radius: 8px;
}

.replan-quick {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.replan-mode {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.replan-label {
  font-weight: 600;
  color: #333;
  white-space: nowrap;
}

.replan-tag {
  cursor: pointer;
  transition: all 0.2s ease;
  padding: 4px 12px;
  border-radius: 6px;
  font-size: 13px;
}

.replan-tag:hover {
  transform: translateY(-1px);
  box-shadow: 0 4px 8px rgba(102, 126, 234, 0.2);
}

.replan-textarea {
  border-radius: 8px;
}

.replan-context {
  padding: 12px;
  background: #fafafa;
  border-radius: 8px;
  border: 1px solid #f0f0f0;
}

.replan-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.replan-field-label {
  font-size: 12px;
  color: #888;
}

.replan-actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
}

.replan-button {
  height: 44px;
  border-radius: 22px;
  font-size: 16px;
  font-weight: 600;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  border: none;
  box-shadow: 0 8px 24px rgba(102, 126, 234, 0.35);
  transition: all 0.3s ease;
}

.replan-button:hover {
  transform: translateY(-2px);
  box-shadow: 0 12px 32px rgba(102, 126, 234, 0.5);
}

.replan-cancel-button {
  height: 44px;
  border-radius: 22px;
  font-size: 16px;
  font-weight: 600;
  border-color: #d9d9d9;
  color: #666;
  transition: all 0.3s ease;
}

.replan-cancel-button:hover {
  border-color: #ff4d4f;
  color: #ff4d4f;
  transform: translateY(-2px);
}

.replan-secondary-button {
  height: 44px;
  border-radius: 22px;
  font-size: 16px;
  font-weight: 600;
  border-color: #91caff;
  color: #1890ff;
  transition: all 0.3s ease;
}

.replan-secondary-button:hover {
  border-color: #1890ff;
  color: #1890ff;
  transform: translateY(-2px);
}

.replan-progress {
  padding: 16px;
  background: linear-gradient(135deg, #f5f7fa 0%, #ffffff 100%);
  border: 1px dashed #667eea;
  border-radius: 12px;
}

.replan-status {
  margin-top: 12px;
  text-align: center;
  color: #667eea;
  font-size: 15px;
  font-weight: 500;
}

/* 每日行程卡片 */
.days-card {
  margin-top: 20px;
}

.day-header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  width: 100%;
}

.day-title {
  font-size: 18px;
  font-weight: 600;
  color: #333;
}

.day-date {
  font-size: 14px;
  color: #999;
}

.day-note-tag {
  margin: 0;
}

.day-slots {
  font-size: 12px;
  color: #667eea;
  background: #f0f5ff;
  padding: 2px 10px;
  border-radius: 12px;
}

.day-info {
  margin-bottom: 20px;
  padding: 16px;
  background: linear-gradient(135deg, #f5f7fa 0%, #ffffff 100%);
  border-radius: 8px;
  border: 1px solid #e8e8e8;
}

.info-row {
  display: flex;
  gap: 12px;
  margin-bottom: 8px;
}

.info-row:last-child {
  margin-bottom: 0;
}

.info-row .label {
  font-weight: 600;
  color: #666;
  min-width: 100px;
}

.info-row .value {
  color: #333;
  flex: 1;
}

/* 卡片样式优化 */
:deep(.ant-card) {
  border-radius: 12px;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.08);
  margin-bottom: 20px;
  transition: all 0.3s ease;
  animation: fadeInUp 0.6s ease-out;
}

:deep(.ant-card:hover) {
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
}

:deep(.ant-card-head) {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white !important;
  border-radius: 12px 12px 0 0;
  font-weight: 600;
}

:deep(.ant-card-head-title) {
  color: white !important;
  font-size: 18px;
}

:deep(.ant-card-head-title span) {
  color: white !important;
}

/* Collapse样式 */
:deep(.ant-collapse) {
  border: none;
  background: transparent;
}

:deep(.ant-collapse-item) {
  margin-bottom: 16px;
  border: 1px solid #e8e8e8;
  border-radius: 12px;
  overflow: hidden;
}

:deep(.ant-collapse-header) {
  background: linear-gradient(135deg, #f5f7fa 0%, #ffffff 100%);
  padding: 16px 20px !important;
  font-weight: 600;
}

:deep(.ant-collapse-content) {
  border-top: 1px solid #e8e8e8;
}

:deep(.ant-collapse-content-box) {
  padding: 20px;
}

/* 统计卡片样式 */
:deep(.ant-statistic-title) {
  font-size: 14px;
  color: #666;
  margin-bottom: 8px;
}

:deep(.ant-statistic-content) {
  font-size: 24px;
  font-weight: 600;
  color: #1890ff;
}

/* 景点卡片样式 */
:deep(.ant-list-item) {
  transition: all 0.3s ease;
}

:deep(.ant-list-item:hover) {
  transform: scale(1.02);
}

/* 动画 */
@keyframes fadeInDown {
  from {
    opacity: 0;
    transform: translateY(-20px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes fadeInUp {
  from {
    opacity: 0;
    transform: translateY(20px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

/* ============ 重排差异标记样式 ============ */
.diff-summary {
  margin-bottom: 20px;
  background: linear-gradient(135deg, #ffffff 0%, #f7f5ff 100%);
  border: 1px solid #d6e4ff;
  border-radius: 12px;
  box-shadow: 0 4px 12px rgba(102, 126, 234, 0.12);
  overflow: hidden;
}

.diff-summary-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: #fff;
}

.diff-summary-title {
  font-size: 16px;
  font-weight: 600;
}

.diff-summary-header :deep(.ant-btn-text) {
  color: #fff;
}

.diff-summary-body {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.diff-summary-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.diff-summary-total {
  font-size: 14px;
  color: #333;
}

.diff-summary-total b {
  color: #722ed1;
  font-size: 18px;
  margin: 0 2px;
}

.diff-legend {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.diff-legend-item {
  font-size: 13px;
  color: #666;
  white-space: nowrap;
}

.diff-summary-days {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.diff-summary-days-label {
  font-size: 13px;
  color: #666;
}

.diff-day-tag {
  cursor: pointer;
  transition: all 0.2s ease;
}

.diff-day-tag:hover {
  transform: translateY(-1px);
  box-shadow: 0 4px 8px rgba(114, 46, 209, 0.25);
}

.diff-highlight-text {
  background: linear-gradient(180deg, transparent 60%, #fff1b8 60%);
  border-radius: 2px;
  padding: 0 2px;
}

.diff-inline-tag {
  margin-left: 6px;
}

.diff-highlight-budget {
  box-shadow: inset 0 0 0 2px #fa8c16;
}

.day-change-tag {
  margin: 0;
}

.diff-tag {
  margin: 0;
}

.diff-removed-note {
  margin-top: 12px;
  padding: 8px 12px;
  background: #fff1f0;
  border: 1px dashed #ffa39e;
  border-radius: 8px;
  color: #cf1322;
  font-size: 13px;
}

/* 时间线停靠点差异高亮 */
.timeline-stop.diff-stop-added {
  background: #f6ffed;
  border-color: #95de64;
  border-left: 4px solid #52c41a;
}

.timeline-stop.diff-stop-removed {
  background: #fff1f0;
  border-color: #ffa39e;
  border-left: 4px solid #ff4d4f;
}

.timeline-stop.diff-stop-changed {
  background: #fff7e6;
  border-color: #ffd591;
  border-left: 4px solid #fa8c16;
}

.timeline-stop.diff-stop-moved {
  background: #f9f0ff;
  border-color: #d3adf7;
  border-left: 4px solid #722ed1;
}

/* 交通段差异高亮 */
.timeline-transport.diff-transport-changed .transport-body {
  background: #fff7e6;
  border-left: 4px solid #fa8c16;
  border-radius: 6px;
  padding-left: 10px;
}

.timeline-transport.diff-transport-added .transport-body {
  background: #f6ffed;
  border-left: 4px solid #52c41a;
  border-radius: 6px;
  padding-left: 10px;
}

.route-change-tag {
  padding: 0 8px;
  background: #fff7e6;
  color: #d46b08;
  border: 1px solid #ffd591;
  border-radius: 10px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

/* 响应式设计 */
@media (max-width: 768px) {
  .result-container {
    padding: 20px 10px;
  }

  .page-header {
    flex-direction: column;
    gap: 16px;
  }
}
</style>

