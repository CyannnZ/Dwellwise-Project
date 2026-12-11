import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({mode})=>({
  envDir: '..',
  plugins: [react(),{
    name:'admin-entry',
    configureServer(server) {
      server.middlewares.use((request,response,next)=>{
        if((request as {url?:string}).url!=='/admin')return next();
        response.writeHead(302,{Location:'/admin/'}).end();
      });
    },
  }],
  build:{rollupOptions:{input:mode==='railway'?['index.html','ops.html']:{advisor:'index.html',admin:'admin/index.html'}}},
  server: { host: '127.0.0.1', port: 5173, strictPort: true,
    proxy: { '/api': { target: mode==='test-console'?'http://127.0.0.1:8138':'http://127.0.0.1:8000', changeOrigin: false } } },
}));
