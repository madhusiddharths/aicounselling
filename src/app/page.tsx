// src/app/page.tsx
import Navbar from './components/Navbar';
import Hero from './components/Hero';
import GuestGate from './components/GuestGate';
import { auth, clerkClient } from '@clerk/nextjs/server';
import { upsertUserFromClerk } from '@/db/users';

export default async function Page() {
  const { userId } = await auth();
  if (userId) {
    const c = await clerkClient();
    const u = await c.users.getUser(userId);

    // Sync user to DB. The page doesn't need the result, so a database outage must not take it down.
    try {
      await upsertUserFromClerk({
        clerk_user_id: u.id,
        email: u.primaryEmailAddress?.emailAddress ?? null,
        first_name: u.firstName ?? null,
        last_name: u.lastName ?? null,
        image_url: u.imageUrl ?? null,
      });
    } catch (err) {
      console.error('[home] could not sync user to the database:', err);
    }
  }

  return (
    <div className="flex min-h-dvh flex-col">
      <Navbar />
      {userId ? <Hero /> : <GuestGate />}
    </div>
  );
}
