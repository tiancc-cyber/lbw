<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { articleApi, platformApi, deployApi } from '../api'
import { isPlatformView } from '../store/session'

const router = useRouter()
const overview = ref<any>({})
const articles = ref<any[]>([])
const deploys = ref<any[]>([])
const customers = ref<any[]>([])
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    if (isPlatformView.value) {
      // 平台视角：平台总览 + 按客户聚合
      // 注意：局部变量不能叫 customers，否则会遮蔽外层 ref，数据永远写不到页面上
      const [o, rows] = await Promise.all([
        platformApi.overview(),
        platformApi.customers(),
      ])
      overview.value = o
      customers.value = rows as any[]
      articles.value = []
      deploys.value = []
    } else {
      const [a, d] = await Promise.all([articleApi.list(), deployApi.list()])
      articles.value = (a as any[]).slice(0, 6)
      deploys.value = (d as any[]).slice(0, 5)
    }
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '加载失败')
  } finally {
    loading.value = false
  }
}
onMounted(load)

function statusText(s: number) {
  return ({ 1: '草稿', 2: '待同步', 3: '已上线' } as any)[s] || '未知'
}
function statusType(s: number) {
  return ({ 1: 'info', 2: 'warning', 3: 'success' } as any)[s] || 'info'
}
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h2>工作台</h2>
        <p>{{ isPlatformView ? '平台整体运营概览' : '客户内容运营概览' }}</p>
      </div>
      <div class="head-actions">
        <el-button v-if="isPlatformView" @click="router.push('/platform/customers')">
          <el-icon><OfficeBuilding /></el-icon>客户管理
        </el-button>
        <el-button type="primary" @click="router.push('/articles')">
          <el-icon><Plus /></el-icon>新建资讯
        </el-button>
      </div>
    </div>

    <!-- 平台统计 -->
    <el-row v-if="isPlatformView" :gutter="16" class="stat-row">
      <el-col :span="6">
        <el-card class="stat-card">
          <div class="stat-icon blue"><el-icon><OfficeBuilding /></el-icon></div>
          <div><div class="stat-label">租户总数</div><div class="stat-value">{{ overview.tenant_count ?? '-' }}</div></div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card class="stat-card">
          <div class="stat-icon purple"><el-icon><User /></el-icon></div>
          <div><div class="stat-label">用户总数</div><div class="stat-value">{{ overview.user_count ?? '-' }}</div></div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card class="stat-card">
          <div class="stat-icon green"><el-icon><Document /></el-icon></div>
          <div><div class="stat-label">资讯总数</div><div class="stat-value">{{ overview.article_count ?? '-' }}</div></div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card class="stat-card">
          <div class="stat-icon orange"><el-icon><Refresh /></el-icon></div>
          <div><div class="stat-label">同步任务</div><div class="stat-value">{{ overview.deploy_count ?? '-' }}</div></div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 租户统计 -->
    <el-row v-else :gutter="16" class="stat-row">
      <el-col :span="8">
        <el-card class="stat-card">
          <div class="stat-icon blue"><el-icon><Document /></el-icon></div>
          <div><div class="stat-label">本租户资讯</div><div class="stat-value">{{ articles.length }}</div></div>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card class="stat-card">
          <div class="stat-icon green"><el-icon><CircleCheck /></el-icon></div>
          <div><div class="stat-label">已上线</div><div class="stat-value">{{ articles.filter(a => a.status === 3).length }}</div></div>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card class="stat-card">
          <div class="stat-icon orange"><el-icon><Refresh /></el-icon></div>
          <div><div class="stat-label">同步记录</div><div class="stat-value">{{ deploys.length }}</div></div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16">
      <el-col :span="16">
        <el-card>
          <template #header>
            <div class="card-head"><span>{{ isPlatformView ? '客户数据' : '最近资讯' }}</span><el-button text @click="router.push(isPlatformView ? '/platform/customers' : '/articles')">查看全部</el-button></div>
          </template>
          <el-table v-if="isPlatformView" :data="customers" size="small">
            <el-table-column prop="name" label="客户" min-width="120" />
            <el-table-column prop="article_count" label="资讯" width="80" />
            <el-table-column prop="online_count" label="已上线" width="90" />
            <el-table-column prop="user_count" label="成员" width="80" />
            <el-table-column prop="domain" label="官网" min-width="160" show-overflow-tooltip />
          </el-table>
          <el-table v-else :data="articles" size="small">
            <el-table-column prop="title" label="标题" min-width="200" show-overflow-tooltip />
            <el-table-column prop="category" label="分类" width="110" />
            <el-table-column label="状态" width="90">
              <template #default="{ row }"><el-tag :type="statusType(row.status) as any" size="small">{{ statusText(row.status) }}</el-tag></template>
            </el-table-column>
            <el-table-column label="更新时间" width="160">
              <template #default="{ row }">{{ row.updated_at?.slice(0, 16)?.replace('T', ' ') }}</template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card>
          <template #header><span>快捷入口</span></template>
          <div class="shortcuts">
            <div class="shortcut" @click="router.push('/articles')"><el-icon><EditPen /></el-icon><span>新建资讯</span></div>
            <div v-if="!isPlatformView" class="shortcut" @click="router.push('/site')"><el-icon><Setting /></el-icon><span>官网配置</span></div>
            <div class="shortcut" @click="router.push('/deploys')"><el-icon><Refresh /></el-icon><span>同步记录</span></div>
            <div v-if="isPlatformView" class="shortcut" @click="router.push('/platform/customers')"><el-icon><OfficeBuilding /></el-icon><span>客户管理</span></div>
            <div v-if="isPlatformView" class="shortcut" @click="router.push('/platform/users')"><el-icon><User /></el-icon><span>用户管理</span></div>
            <div v-if="isPlatformView" class="shortcut" @click="router.push('/platform/settings')"><el-icon><Tools /></el-icon><span>平台设置</span></div>
          </div>
        </el-card>
        <el-card style="margin-top:16px">
          <template #header><span>最近同步</span></template>
          <div v-if="!deploys.length" class="empty">暂无同步记录</div>
          <div v-for="d in deploys" :key="d.id" class="deploy-row">
            <span>{{ d.created_at?.slice(5, 16)?.replace('T', ' ') }}</span>
            <el-tag :type="d.status === 'success' ? 'success' : d.status === 'failed' ? 'danger' : 'warning'" size="small">{{ d.status }}</el-tag>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<style scoped>
.page-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.head-actions { display: flex; gap: 8px; }
.page-head h2 { margin: 0 0 4px; font-size: 20px; }
.page-head p { margin: 0; color: #94a3b8; font-size: 13px; }
.stat-row { margin-bottom: 16px; }
.stat-card { display: flex; align-items: center; gap: 16px; }
.stat-icon { width: 48px; height: 48px; border-radius: 10px; display: flex; align-items: center; justify-content: center; font-size: 22px; }
.stat-icon.blue { background: #eff6ff; color: #2563eb; }
.stat-icon.purple { background: #f5f3ff; color: #7c3aed; }
.stat-icon.green { background: #ecfdf5; color: #059669; }
.stat-icon.orange { background: #fff7ed; color: #ea580c; }
.stat-label { color: #64748b; font-size: 12px; }
.stat-value { font-size: 24px; font-weight: 600; color: #0f172a; }
.card-head { display: flex; justify-content: space-between; align-items: center; }
.shortcuts { display: flex; flex-direction: column; gap: 8px; }
.shortcut { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 6px; background: #f8fafc; cursor: pointer; font-size: 13px; color: #334155; }
.shortcut:hover { background: #eff6ff; color: #2563eb; }
.empty { color: #94a3b8; font-size: 13px; text-align: center; padding: 16px 0; }
.deploy-row { display: flex; justify-content: space-between; align-items: center; padding: 6px 0; font-size: 12px; color: #64748b; border-bottom: 1px solid #f1f5f9; }
</style>
