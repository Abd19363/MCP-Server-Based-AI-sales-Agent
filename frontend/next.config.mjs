function backendOrigin() {
  const raw = (
    process.env.BACKEND_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    ""
  )
    .trim()
    .replace(/\/+$/, "");

  if (!raw) return "";
  if (/localhost|127\.0\.0\.1|vercel\.app/i.test(raw)) return "";
  return raw;
}

function shopifyFrameAncestors() {
  const rawShop = (
    process.env.SHOPIFY_SHOP ||
    process.env.NEXT_PUBLIC_SHOPIFY_SHOP ||
    ""
  )
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/\/+$/, "");

  const ancestors = rawShop
    ? `https://${rawShop} https://admin.shopify.com`
    : "https://admin.shopify.com";

  return `frame-ancestors ${ancestors};`;
}

const backendUrl = backendOrigin();

/** @type {import('next').NextConfig} */
const nextConfig = {
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          {
            key: "Content-Security-Policy",
            value: shopifyFrameAncestors(),
          },
        ],
      },
    ];
  },
  async rewrites() {
    if (!backendUrl) {
      return [];
    }

    return [
      {
        source: "/backend/:path*",
        destination: `${backendUrl}/:path*`,
      },
    ];
  },
};

export default nextConfig;
