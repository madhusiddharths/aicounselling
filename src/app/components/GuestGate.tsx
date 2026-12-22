'use client';

import { useEffect, useState } from 'react';
import { SignInButton } from '@clerk/nextjs';
import { GuestContext, wakeBackend } from '@/lib/api';
import Hero from './Hero';
import SafetyNote from './SafetyNote';

/** Homepage for signed-out visitors: read the notice, then continue as a guest or sign in. */
export default function GuestGate() {
  const [isGuest, setIsGuest] = useState(false);

  // Start the backend while the visitor reads the notice.
  useEffect(wakeBackend, []);

  if (isGuest) {
    return (
      <GuestContext.Provider value={true}>
        <Hero />
      </GuestContext.Provider>
    );
  }

  return (
    <main className="wrap flex flex-1 flex-col gap-6 py-8 sm:py-10">
      <header className="rule-head">
        <h1 className="text-3xl font-semibold tracking-tight text-ink-hi sm:text-[2.75rem] sm:leading-tight">
          Try the demo
        </h1>
        <p className="mt-2 max-w-2xl text-muted">
          Serenity is an AI companion you can chat with, talk to, or meet on camera. It is a portfolio project, not
          therapy or medical care.
        </p>
      </header>

      <section className="pane max-w-2xl p-5 sm:p-6">
        <h2 className="font-semibold text-ink-hi">Before you start</h2>
        <ul className="mt-3 list-disc space-y-2 pl-5">
          <li>
            Please make something up. Don&apos;t share your name, health details or anything private: messages go to
            Google&apos;s AI, where people may review them.
          </li>
          <li>In voice and live sessions, your recording goes to Google to be turned into text.</li>
          <li>We don&apos;t save guest chats or recordings. Closing or reloading this page clears the conversation.</li>
          <li>Guests get a small number of messages a day.</li>
        </ul>
        <div className="mt-6 flex flex-wrap gap-3">
          <button type="button" className="btn btn-primary" onClick={() => setIsGuest(true)}>
            I&apos;m 18 or older, continue as guest
          </button>
          <SignInButton mode="modal">
            <button type="button" className="btn btn-line">
              Sign in instead
            </button>
          </SignInButton>
        </div>
      </section>

      <SafetyNote />
    </main>
  );
}
