import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";
import { AppShell } from "@/components/shell/app-shell";
import { AuthProvider } from "@/lib/auth/auth-provider";
import { TenantProvider } from "@/features/tenants/tenant-provider";
import { TourProvider } from "@/features/tour";
import { UndoProvider } from "@/features/undo";
import { OfflineBar } from "@/features/offline";
import { Suspense } from "react";
import { PageGuard } from "@/features/access";
import { PageSkeleton } from "@/components/ui/skeleton";
import { EARLY_SPANISH } from "@/lib/i18n/early";

export const metadata: Metadata = {
  title: "Racklore AI",
  description: "Installed-base inventory and lifecycle risk for plant controls",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-canvas text-sm text-ink antialiased">
        {/* Brief 348: a Spanish reader's words are asked for before the app's scripts run. */}
        <script dangerouslySetInnerHTML={{ __html: EARLY_SPANISH }} />
        <div className="root">
        <OfflineBar />
        <AuthProvider>
        <TenantProvider>
        <TourProvider>
        <UndoProvider>
        {/* Brief 230: who may open this page. The server checks the same matrix. */}
        <AppShell><Suspense fallback={<PageSkeleton heading />}><PageGuard>{children}</PageGuard></Suspense></AppShell>
        </UndoProvider>
        </TourProvider>
        </TenantProvider>
        </AuthProvider>
        </div>
      </body>
    </html>
  );
}
