import vue from 'eslint-plugin-vue'
import tseslint from 'typescript-eslint'

// 扁平配置（ESLint 9）。产物 dist/ 与 node_modules/ 不参与检查。
// 第一批不做 scoped CSS / CSS Modules（方案 D6），因此模板里只用全局 class 名。
export default [
  { ignores: ['dist/**', 'node_modules/**', 'src/styles/**'] },
  ...tseslint.configs.recommended,
  ...vue.configs['flat/recommended'],
  {
    files: ['**/*.vue'],
    languageOptions: {
      parserOptions: { parser: tseslint.parser },
    },
  },
  {
    rules: {
      // 页面组件与迁移前 HTML 的语义一一对应，单文件名单独放行
      'vue/multi-word-component-names': 'off',
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
      '@typescript-eslint/no-explicit-any': 'error',
    },
  },
]
