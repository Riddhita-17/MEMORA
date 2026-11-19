import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            {
              name: 'vendor-graph',
              test: /node_modules[\\/](?:@xyflow|d3-)/,
            },
            {
              name: 'vendor-markdown',
              test: /node_modules[\\/](?:react-markdown|remark|rehype|unified|mdast|micromark|hast|vfile|unist)/,
            },
            {
              name: 'vendor-react',
              test: /node_modules[\\/](?:react|react-dom|react-router|scheduler)/,
            },
          ],
        },
      },
    },
  },
})
