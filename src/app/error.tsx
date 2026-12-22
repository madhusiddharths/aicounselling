'use client';

/** Shown when a page or server action fails, e.g. because the database is unreachable. */
export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <main className="mx-auto flex min-h-screen max-w-lg flex-col justify-center gap-4 p-6">
      <h1 className="text-2xl font-semibold text-ink-hi">Something went wrong on our side</h1>
      <p>The app isn&apos;t available right now. Please try again in a few minutes.</p>
      <p>
        If you need to talk to someone now, call or text <a className="underline" href="tel:988">988</a> (Suicide &amp;
        Crisis Lifeline, US), any time. If anyone is in immediate danger, call 911.
      </p>
      <button onClick={reset} className="btn btn-primary self-start">Try again</button>
    </main>
  );
}
