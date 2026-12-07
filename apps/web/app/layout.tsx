import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";
import Nav from "@/components/Nav";
import { AuthProvider } from "@/lib/auth/auth-provider";
import { TenantProvider } from "@/features/tenants/tenant-provider";

export const metadata: Metadata = {
  title: "Racklore AI",
  description: "Installed-base inventory for plant controls",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-canvas text-ink text-sm">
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
