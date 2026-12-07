import type { Metadata } from "next";
import "./globals.css";
import Nav from "@/components/Nav";
import { AuthProvider } from "@/lib/auth/auth-provider";
import { TenantProvider } from "@/features/tenants/tenant-provider";

export const metadata: Metadata = {
  title: "Controls Lifecycle",
  description: "Installed-base inventory for plant controls",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-slate-100 text-slate-900 text-sm">
        <AuthProvider>
        <TenantProvider>
        <Nav />
        <main className="mx-auto max-w-[1300px] px-4 py-4">{children}</main>
        </TenantProvider>
        </AuthProvider>
      </body>
    </html>
  );
}
