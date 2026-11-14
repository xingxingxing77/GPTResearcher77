import withPWAInit from "@ducanh2912/next-pwa";

/** @type {import('next').NextConfig} */
const nextConfig = {
  images: {
    remotePatterns: [
      {
        hostname: 'www.google.com',
      },
      {
        hostname: 'www.google-analytics.com',
      },
      {
        hostname: 'localhost',
      }
    ],
  },
  // Proxy /outputs requests to the backend server for generated images
  async rewrites() {
    // 服务端转发用内部地址（容器内 backend:8000）；宿主开发回退公开地址
    const backendUrl = process.env.GPTR_INTERNAL_BACKEND_URL || process.env.NEXT_PUBLIC_GPTR_API_URL || 'http://localhost:8000';
    return [
      {
        source: '/outputs/:path*',
        destination: `${backendUrl}/outputs/:path*`,
      },
    ];
  },
};

const withPWA = withPWAInit({
  dest: "public",
  register: true,
  skipWaiting: true,
  disable: process.env.NODE_ENV === "development",
});

export default withPWA(nextConfig);
