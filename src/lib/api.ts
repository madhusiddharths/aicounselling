'use client';

import { createContext, useCallback, useContext } from 'react';
import { useAuth } from '@clerk/nextjs';

const BASE_URL = process.env.NEXT_PUBLIC_FASTAPI_BASE_URL || 'http://localhost:8000';

export type BackendReply = {
  final_response: string;
  audio_base64?: string;
};

/** True inside the app once a visitor has chosen "Continue as guest". */
export const GuestContext = createContext(false);
export const useIsGuest = () => useContext(GuestContext);

/** Starts the backend if it is asleep, so it is ready sooner when the first message is sent. */
export function wakeBackend() {
  fetch(`${BASE_URL}/`, { mode: 'no-cors' }).catch(() => {});
}

/** Returns a function that POSTs to the Python backend as the signed-in user, or as a guest. */
export function usePostToBackend() {
  const { getToken } = useAuth();
  const isGuest = useIsGuest();

  return useCallback(
    async (path: string, body: FormData | Record<string, unknown>): Promise<BackendReply> => {
      const headers: Record<string, string> = {};
      if (isGuest) {
        headers['X-Guest'] = '1';
      } else {
        const token = await getToken();
        if (!token) throw new Error('Not signed in');
        headers.Authorization = `Bearer ${token}`;
      }

      const isForm = body instanceof FormData;
      if (!isForm) headers['Content-Type'] = 'application/json';

      const res = await fetch(`${BASE_URL}${path}`, {
        method: 'POST',
        headers,
        body: isForm ? body : JSON.stringify(body),
      });
      if (!res.ok) throw new Error(`Backend returned ${res.status}`);
      return res.json();
    },
    [getToken, isGuest],
  );
}
