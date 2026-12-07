import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";
import { AppShell } from "@/components/shell/app-shell";
import { AuthProvider } from "@/lib/auth/auth-provider";
import { TenantProvider } from "@/features/tenants/tenant-provider";

export const metadata: Metadata = {
  title: "Racklore AI",
  description: "Installed-base inventory and lifecycle risk for plant controls",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-canvas text-sm text-ink antialiased">
        <AuthProvider>
        <TenantProvider>
        <AppShell>{children}</AppShell>
        </TenantProvider>
        </AuthProvider>
      </body>
    </html>
  );
}
