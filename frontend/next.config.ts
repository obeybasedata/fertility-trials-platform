import type { NextConfig } from 'next';

const repositoryName = process.env.GITHUB_REPOSITORY?.split('/')[1] || 'fertility-trials-platform';
const isGitHubPages = process.env.GITHUB_PAGES === 'true';

const nextConfig: NextConfig = {
  output: 'export',
  ...(isGitHubPages ? { basePath: `/${repositoryName}` } : {}),
  trailingSlash: true,
  images: { unoptimized: true },
};

export default nextConfig;
