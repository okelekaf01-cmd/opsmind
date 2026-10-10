import type { NextConfig } from "next";

const desktop = process.env.OPSMIND_DESKTOP === '1';
const apiOrigin = (process.env.OPSMIND_API_ORIGIN || 'http://localhost:8000').replace(/\/$/, '');
const parsedOrigin = new URL(apiOrigin);
if (!['http:', 'https:'].includes(parsedOrigin.protocol) || parsedOrigin.username || parsedOrigin.password || parsedOrigin.pathname !== '/' || parsedOrigin.search || parsedOrigin.hash) {
  throw new Error('OPSMIND_API_ORIGIN must be an HTTP(S) origin without credentials or path');
}
if (desktop && apiOrigin !== 'http://127.0.0.1:8001') {
  throw new Error('Desktop builds require OPSMIND_API_ORIGIN=http://127.0.0.1:8001');
}

const nextConfig: NextConfig = {
  distDir: desktop ? '.next-desktop' : '.next',
  async rewrites() {
    return [
      {
        source:      '/api/:path*',
        destination: `${apiOrigin}/api/:path*`,
      },
    ]
  },
};

export default nextConfig;
