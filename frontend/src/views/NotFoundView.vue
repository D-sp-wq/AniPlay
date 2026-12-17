<!-- 访问了不存在的网址时显示 -->
<template>
  <section class="py-20 text-center">
    <p class="text-5xl font-bold text-slate-300 dark:text-slate-700">404</p>
    <p class="mt-4 text-slate-600 dark:text-slate-400">这个页面不存在。</p>
    <RouterLink to="/" class="mt-6 inline-block rounded-md bg-rose-600 px-4 py-2 text-sm text-white hover:bg-rose-500">
      回到首页
    </RouterLink>
  </section>
</template>
