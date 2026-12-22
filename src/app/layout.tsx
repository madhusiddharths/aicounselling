// src/app/layout.tsx
import './globals.css';
import type { Metadata, Viewport } from 'next';
import { ClerkProvider } from '@clerk/nextjs';
import { IBM_Plex_Sans, JetBrains_Mono } from 'next/font/google';
import { clerkAppearance } from './clerkAppearance';

const plex = IBM_Plex_Sans({ weight: ['400', '500', '600'], subsets: ['latin'], variable: '--font-plex' });
const jbmono = JetBrains_Mono({ weight: ['400', '500', '600'], subsets: ['latin'], variable: '--font-jbmono' });

export const metadata: Metadata = {
  title: 'Serenity AI',
  description: 'A virtual companion to talk things through by text, voice or video.',
};

export const viewport: Viewport = { themeColor: '#0a0a0a' };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <ClerkProvider
      signInUrl="/sign-in"
      signUpUrl="/sign-up"
      afterSignOutUrl="/"
      appearance={clerkAppearance}
    >
      <html lang="en" className={`${plex.variable} ${jbmono.variable}`}>
        <body className="min-h-dvh">{children}</body>
      </html>
    </ClerkProvider>
  );
}
