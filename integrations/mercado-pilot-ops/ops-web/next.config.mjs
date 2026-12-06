const operationsOrigin = process.env.PILOT_OPS_ORIGIN
  || "https://pilot-ops-origin.sasakic.cc";

export default {
  poweredByHeader: false,
  async headers() {
    return [{
      source: "/pilot-ops/mirror/:path*",
      headers: [
        { key: "Content-Security-Policy", value: "frame-ancestors 'self'" },
        { key: "X-Frame-Options", value: "SAMEORIGIN" },
      ],
    }];
  },
  async redirects() {
    return [{
      source: "/:path*",
      has: [{ type: "host", value: "mercado-pilot-ops.vercel.app" }],
      destination: "https://pilot-ops.sasakic.cc/:path*",
      permanent: false,
    }];
  },
  async rewrites() {
    return [
      { source: "/", destination: "/ops-entry.html" },
      { source: "/api/ops/:path*", destination: `${operationsOrigin}/api/ops/:path*` },
    ];
  },
};
