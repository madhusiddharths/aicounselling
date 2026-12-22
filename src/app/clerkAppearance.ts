import type { ClerkProvider } from '@clerk/nextjs';
import type { ComponentProps } from 'react';

/** Clerk widgets take literal colours. Keep these in step with @theme in globals.css. */
export const clerkAppearance: ComponentProps<typeof ClerkProvider>['appearance'] = {
  variables: {
    colorBackground: '#111111',
    colorForeground: '#ececec',
    colorMutedForeground: '#a0a0a0',
    colorPrimary: '#ff4133',
    colorPrimaryForeground: '#0a0a0a',
    colorNeutral: '#ffffff',
    colorInput: '#0a0a0a',
    colorInputForeground: '#ececec',
    colorDanger: '#f2b84b',
    colorSuccess: '#5fd38d',
    borderRadius: '3px',
    fontFamily: 'var(--font-plex), ui-sans-serif, system-ui, sans-serif',
  },
};
