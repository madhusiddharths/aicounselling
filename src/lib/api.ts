const BASE_URL = process.env.NEXT_PUBLIC_FASTAPI_BASE_URL || 'http://localhost:8000';

export type BackendReply = {
  final_response: string;
  audio_base64?: string;
};

/** POST to the Python backend as the signed-in user. Pass getToken from Clerk's useAuth(). */
export async function postToBackend(
  path: string,
  body: FormData | Record<string, unknown>,
  getToken: () => Promise<string | null>,
): Promise<BackendReply> {
  const token = await getToken();
  if (!token) throw new Error('Not signed in');

  const isForm = body instanceof FormData;
  const res = await fetch(`${BASE_URL}${path}`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      ...(isForm ? {} : { 'Content-Type': 'application/json' }),
    },
    body: isForm ? body : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`Backend returned ${res.status}`);
  return res.json();
}
