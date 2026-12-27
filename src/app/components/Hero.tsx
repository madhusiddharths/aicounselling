// src/app/components/Hero.tsx
'use client';

import { useState, useMemo } from 'react';
import ChatPane from './chat/ChatPane';
import SafetyNote from './SafetyNote';
import { useUser } from '@clerk/nextjs';
import VoiceCircle from './VoiceCircle';
import LiveSession from './LiveSession';

const FASTAPI_BASE_URL = process.env.NEXT_PUBLIC_FASTAPI_BASE_URL || 'http://localhost:8000';

type ModeChoice = 'text' | 'voice' | 'video';

type PublicMetadataShape = {
  preferredMode?: string;
  mode?: string;
  preferences?: { mode?: string };
};

function coerceMode(s: string | undefined | null): ModeChoice {
  const v = String(s ?? '').toLowerCase();
  if (v === 'text' || v === 'voice' || v === 'video') return v;
  if (v === 'multimodal') return 'voice';
  return 'voice';
}

export default function Hero() {
  const { user, isLoaded } = useUser();

  // Initial mode derived from user preferences, but now managed by useState
  const initialMode: ModeChoice = useMemo(() => {
    if (!isLoaded) return 'voice';
    const pm = (user?.publicMetadata ?? {}) as PublicMetadataShape;
    const picked = pm.preferences?.mode ?? pm.preferredMode ?? pm.mode ?? '';
    return coerceMode(picked);
  }, [isLoaded, user?.publicMetadata]);

  const [mode, setMode] = useState<ModeChoice>(initialMode); // State for mode selection

  async function processSpeech() {
    if (!user?.id) return;
    try {
      const url = `${FASTAPI_BASE_URL}/process_speech?userid=${encodeURIComponent(user.id)}`;
      const res = await fetch(url);
      const json = await res.json();
      if (!res.ok) {
        console.error('Process failed:', json);
        return;
      }
      console.log('process_speech response:', json);
      // you can toast this JSON or render the answer in UI
    } catch (e) {
      console.error('Process request failed', e);
    }
  }

  const modeLabels = {
    text: "Chat",
    voice: "Voice",
    video: "Live Session"
  };

  return (
    <main className="wrap flex flex-1 flex-col gap-6 py-8 sm:py-10">
      <header className="rule-head">
        <h1 className="text-3xl font-semibold tracking-tight text-ink-hi sm:text-[2.75rem] sm:leading-tight">
          How are you feeling?
        </h1>
        <p className="mt-2 text-muted">
          I&apos;m here to listen, whether you want to chat, talk, or share face-to-face.
        </p>
      </header>

      <section className="pane flex h-[clamp(28rem,calc(100dvh-22rem),44rem)] flex-col overflow-hidden">
        <div className="pane-bar shrink-0" role="group" aria-label="How to talk">
          {(['text', 'voice', 'video'] as const).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={mode === m}
              onClick={() => setMode(m)}
              className={`-mb-px h-11 flex-1 whitespace-nowrap border-b-2 px-2 font-mono text-[13px] transition-colors sm:flex-none sm:px-6 ${
                mode === m
                  ? 'border-signal text-ink-hi'
                  : 'border-transparent text-muted hover:text-ink'
              }`}
            >
              {modeLabels[m]}
            </button>
          ))}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {mode === 'text' && <ChatPane />}

          {mode === 'voice' && (
            <div className="flex min-h-full items-center justify-center p-6">
              {isLoaded && user?.id ? (
                <VoiceCircle userId={user.id} uploadUrl="/api/audio" />
              ) : (
                <p className="text-muted">Sign in to start a voice session.</p>
              )}
            </div>
          )}

          {mode === 'video' && (
            <div className="flex min-h-full items-center justify-center p-4 sm:p-6">
              {isLoaded && user?.id ? (
                <LiveSession userId={user.id} />
              ) : (
                <p className="text-muted">Sign in to start a video session.</p>
              )}
            </div>
          )}
        </div>
      </section>

      <SafetyNote />
    </main>
  );
}
