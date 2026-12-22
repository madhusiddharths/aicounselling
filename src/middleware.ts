// src/middleware.ts
import { clerkMiddleware, createRouteMatcher, clerkClient } from '@clerk/nextjs/server';
import { NextResponse, type NextRequest } from 'next/server';

const isPublic = createRouteMatcher([
  '/sign-in(.*)',
  '/sign-up(.*)',
  '/api/webhooks/clerk(.*)',
]);

// routes that are allowed even when not onboarded
const isOnboarding = createRouteMatcher(['/onboarding(.*)']);

// (optional) allow health/ping if you add one later
// const isHealth = createRouteMatcher(['/api/health(.*)']);

// With guest access on, signed-out visitors can open the homepage. It offers guest use or sign-in.
const guestAccess = process.env.GUEST_ACCESS === 'true';

// In a container the server listens on 0.0.0.0, and req.url carries that address. Redirects need the one the
// visitor used.
function publicUrl(req: NextRequest): URL {
  const host = req.headers.get('host') ?? req.nextUrl.host;
  const proto = req.headers.get('x-forwarded-proto')?.split(',')[0].trim() ?? req.nextUrl.protocol.replace(':', '');
  return new URL(req.nextUrl.pathname + req.nextUrl.search, `${proto}://${host}`);
}

export default clerkMiddleware(async (auth, req) => {
  // Allow public routes through
  if (isPublic(req)) return NextResponse.next();

  // Require auth everywhere else
  const { userId, redirectToSignIn } = await auth();
  if (!userId && guestAccess && req.nextUrl.pathname === '/') return NextResponse.next();
  if (!userId) return redirectToSignIn({ returnBackUrl: publicUrl(req) });

  // If already on the onboarding flow, allow it
  if (isOnboarding(req)) return NextResponse.next();

  // Check Clerk publicMetadata for the flag set after onboarding is saved
  const client = await clerkClient();
  const user = await client.users.getUser(userId);
  const onboarded = Boolean(user.publicMetadata?.onboarded);

  if (!onboarded) {
    const url = new URL('/onboarding', publicUrl(req));
    // optional: preserve original destination so you can redirect back after finishing
    url.searchParams.set('returnTo', req.nextUrl.pathname + req.nextUrl.search);
    return NextResponse.redirect(url);
  }

  // All good — proceed
  return NextResponse.next();
});

export const config = {
  matcher: ['/((?!_next|.*\\..*).*)'],
};
