/** @type {import('next').NextConfig} */
const parsedCpus = Number(process.env.NEXT_BUILD_CPUS);
const nextConfig = {
  reactStrictMode: true,
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  experimental: {
    cpus: Number.isFinite(parsedCpus) && parsedCpus > 0 ? parsedCpus : process.platform === "win32" ? 1 : 2,
  },
};

export default nextConfig;
