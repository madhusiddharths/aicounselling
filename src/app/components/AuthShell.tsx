import Brand from './Brand';
import SafetyNote from './SafetyNote';

/** Page frame shared by the sign-in and sign-up routes. */
export default function AuthShell({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-8 px-4 py-10">
      <Brand />
      {children}
      <div className="max-w-sm text-center">
        <SafetyNote />
      </div>
    </main>
  );
}
