<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { isPlatformView } from '../store/session'
import ArticleEditor from './ArticleEditor.vue'

const route = useRoute()
const router = useRouter()
const id = route.params.id as string | undefined  // /articles/new 时无 id，走新建
const tenantId = isPlatformView.value && route.query.tenantId ? Number(route.query.tenantId) : null

function done() {
  router.push('/articles')
}
</script>

<template>
  <ArticleEditor
    :article-id="id"
    :scope-tenant-id="tenantId"
    @done="done"
    @cancel="done"
  />
</template>
