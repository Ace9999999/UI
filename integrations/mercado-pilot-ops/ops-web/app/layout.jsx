import "./globals.css";

export const metadata = {
  title: "三市场股票交易台",
  description: "美国、罗马尼亚和墨西哥股票的本地模拟交易工作台。",
};

export const viewport = { themeColor: "#0e1210", colorScheme: "dark" };

export default function RootLayout({ children }) {
  return <html lang="zh-CN" data-type="software"><body>{children}</body></html>;
}
